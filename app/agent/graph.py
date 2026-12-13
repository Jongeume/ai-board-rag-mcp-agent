import json
import logging
import os
from itertools import chain
from pathlib import Path
from uuid import uuid4

from flask import current_app, has_app_context
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph

from app import _AI_DEFAULTS, db, llm, repo
from app.agent import compose as composer
from app.agent.intent import extract_keyword, route
from app.agent.state import AgentState, Draft, NO_CHAT_MODEL
from app.mcp.client import open_session
from app.mcp.registry import ToolContext
from app.rag import ask, store


logger = logging.getLogger(__name__)
_checkpoint_serializer = JsonPlusSerializer()
TOOL_LIMIT = 3
REQUIRED = {
    "rag_qa": ("rag_ask",),
    "duplicate_check": ("detect_duplicate",),
    "writing_help": ("suggest_tags",),
    "thread_summary": ("get_post", "summarize_thread"),
    "check_draft": ("detect_duplicate", "suggest_tags"),
}


def _log(state, node, kind="node", **fields):
    key = "AGENT_LOG_PATH"
    configured = current_app.config.get(key) if has_app_context() else os.getenv(key)
    path = Path(db.resolve_repo_path(str(configured or "").strip() or _AI_DEFAULTS[key]))
    entry = {"run_id": state["run_id"], "ts": repo.now_iso(), "node": node, "kind": kind, **fields}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        logger.exception("Agent 실행 로그를 저장하지 못했습니다")


def _log_final(state, node):
    _log(
        state, node, kind="final", intent=state.get("intent"), route_source=state.get("route_source"),
        tools_used=state["tools_used"], failures=state["failures"], step_count=state["step_count"],
    )


def _required(state):
    if state["intent"] == "thread_summary" and state.get("post_id") is None:
        return ("search_posts",)
    return REQUIRED[state["intent"]]


def _rule_attempts(state):
    return {step["tool"] for step in state["steps"] if step["source"] == "rules"}


def _related_ids(state, min_score):
    if state["intent"] != "check_draft":
        return []
    for message in reversed(state["messages"]):
        if isinstance(message, ToolMessage) and message.name == "detect_duplicate":
            payload = json.loads(message.content)
            if payload["ok"]:
                candidates = payload["result"]["candidates"]
                return [hit["post_id"] for hit in candidates if hit["score"] >= min_score][:2]
    return None  # Duplicate detection has not produced a result yet.


def _pending_related_ids(state, candidate_ids):
    if not candidate_ids:
        return candidate_ids
    handled_ids = {
        step["args"]["post_id"] for step in state["steps"]
        if step["tool"] == "get_post" and (step["ok"] or step["source"] == "rules")
    }
    return [post_id for post_id in candidate_ids if post_id not in handled_ids]


def _budget_calls(calls, required, pending, attempted, remaining, detail_reserve):
    first_attempts = {}
    for index, call in enumerate(calls):
        if call["name"] in pending and call["name"] not in attempted:
            first_attempts.setdefault(call["name"], index)
    # Reserve rule retries for every pending tool, including those the model first attempts now.
    limit = max(0, remaining - len(pending) - detail_reserve)
    needed = set(first_attempts.values())
    prioritized = sorted(range(len(calls)), key=lambda i: (i not in needed, calls[i]["name"] not in required))
    return [calls[i] for i in sorted(prioritized[:limit])]


def _rule_calls(state, pending, detail_ids):
    draft = state.get("draft") or {}
    body = draft.get("body") or ""
    draft_args = {"body": body if body.strip() else state["request"]}
    if draft.get("title"):
        draft_args["title"] = draft["title"]

    if state["intent"] == "check_draft" and "detect_duplicate" in pending:
        # Candidate IDs become available after this part of the rule pass.
        return [("detect_duplicate", draft_args)], []

    calls = []
    failures = []
    for name in pending:
        if name == "search_posts":
            keyword = extract_keyword(state["request"])
            if keyword is None:
                failures.append("검색에 사용할 핵심어가 없습니다")
                continue
            args = {"keyword": keyword}
        elif name == "rag_ask":
            args = {"question": state["request"]}
        elif name in ("get_post", "summarize_thread"):
            args = {"post_id": state["post_id"]}
        else:
            args = draft_args
        calls.append((name, args))
    calls.extend(("get_post", {"post_id": post_id}) for post_id in detail_ids)
    return calls, failures


def _out_of_int64(value):
    # Track only ancestors so shared containers are allowed, while cycles are rejected.
    ancestors = set()
    pending = [(value, False)]
    while pending:
        item, leaving = pending.pop()
        if leaving:
            ancestors.remove(id(item))
            continue
        if isinstance(item, int) and not -(2**63) <= item <= 2**63 - 1:
            return True
        if isinstance(item, dict):
            children = chain.from_iterable(item.items())
        elif isinstance(item, (list, tuple, set, frozenset)):
            children = item
        else:
            continue
        if id(item) in ancestors:
            return True
        ancestors.add(id(item))
        pending.append((item, True))
        pending.extend((child, False) for child in children)
    return False


def _can_checkpoint(message):
    try:
        _checkpoint_serializer.dumps_typed(message)
    except Exception:
        return False
    return True


def _checkpoint_selection(message, calls, failures):
    content = message.content
    if len(calls) < len(message.tool_calls) and isinstance(content, list):
        content = [
            block for block in content
            if not isinstance(block, dict) or block.get("type") != "function_call_signature"
        ]
    candidate = message.model_copy(update={"content": content, "tool_calls": calls, "invalid_tool_calls": []})
    if _can_checkpoint(candidate):
        return candidate

    saved = AIMessage(content="", tool_calls=calls)
    fields = ("id", "additional_kwargs", "response_metadata", "usage_metadata", "content")
    dropped = list(candidate.model_extra or {})
    dropped.extend(
        field for field in type(candidate).model_fields
        if field not in fields and field not in ("tool_calls", "invalid_tool_calls")
        and getattr(candidate, field) != getattr(saved, field, None)
    )
    for field in fields:
        value = getattr(candidate, field)
        updated = saved.model_copy(update={field: value})
        if _can_checkpoint(updated):
            saved = updated
            continue
        dropped.append(field)
        if field == "additional_kwargs":
            kept_kwargs = {}
            for key, item in value.items():
                kwargs = {**kept_kwargs, key: item}
                updated = saved.model_copy(update={field: kwargs})
                if _can_checkpoint(updated):
                    kept_kwargs = kwargs
                    saved = updated
    failures.append(f"tool 선택 LLM 실패: 저장할 수 없는 값이 있어 버린 필드: {', '.join(dropped)}")
    return saved


def _error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


def _wrong_target(target, actual):
    return _error("target_mismatch", f"대상 글 번호 {target}와 일치하지 않습니다 (실제: {actual})")


async def _tool_response(by_name, call):
    name = call["name"]
    if name not in by_name:
        return _error("unknown_tool", f"알 수 없는 도구입니다: {name}")
    try:
        message = await by_name[name].ainvoke({**call, "type": "tool_call"})
        response = json.loads(message.text)
        if response["ok"] is True and "result" in response:
            return response
        if response["ok"] is False and isinstance(response["error"]["message"], str):
            return response
        raise ValueError("tool 결과 형식이 올바르지 않습니다")
    except (llm.LLMError, store.IndexMissingError, store.IndexMismatchError) as exc:
        return _error("upstream_error", str(exc))
    except Exception as exc:
        return _error("internal_error", str(exc) or type(exc).__name__)


def build_graph(tools, model, ctx: ToolContext, max_steps=6, *, checkpointer=None):
    by_name = {item.name: item for item in tools}

    def classify(state):
        decision = route(state, model)
        _log(
            state, "classify", request=state["request"][:200],
            intent=decision["intent"], route_source=decision["route_source"],
        )
        return decision

    async def select_tool(state):
        steps = state["steps"]
        required = _required(state)
        rule_attempts = _rule_attempts(state)
        pending = [name for name in required if name not in state["tools_used"] and name not in rule_attempts]
        failed_rules = rule_attempts.intersection(required).difference(state["tools_used"])
        attempted = {step["tool"] for step in steps}
        related_ids = _related_ids(state, ctx.min_score)
        detail_ids = _pending_related_ids(state, related_ids)
        continuing = bool(
            state["intent"] == "check_draft" and steps
            and steps[-1]["tool"] == "detect_duplicate" and steps[-1]["source"] == "rules"
        )
        failures = []
        selection = AIMessage(content="")
        kept = []
        skipped_tools = []
        if not continuing:
            try:
                if model is None:
                    raise llm.LLMError(state.get("model_error", NO_CHAT_MODEL))
                draft_instructions = ""
                if related_ids:
                    draft_instructions = f"get_post로 조회가 필요한 관련 글 번호: {related_ids}\n"
                prompt = SystemMessage(content=(
                    "게시판 도우미입니다. 결과를 확인하며 필요한 tool을 고르고, 완료하면 tool 호출 없이 끝내세요.\n"
                    "본문 인자는 초안 본문을 사용하고, 초안 본문이 없으면 요청을 사용하세요.\n"
                    f"요청 유형: {state['intent']}\n필수 tool: {', '.join(required)}\n"
                    f"대상 글 번호: {state.get('post_id')}\n"
                    f"{draft_instructions}"
                    f"초안: {json.dumps(state.get('draft'), ensure_ascii=False)}"
                ))
                response = await model.bind_tools(tools).ainvoke([prompt, *state["messages"]])
                for invalid in response.invalid_tool_calls:
                    name = invalid.get("name") or "이름 없음"
                    reason = invalid.get("error") or "tool 호출 인자를 해석할 수 없습니다"
                    failures.append(f"tool 선택 LLM 실패 ({name}): {reason}")
                for call in response.tool_calls:
                    if call["name"] in failed_rules:
                        skipped_tools.append(call["name"])
                        continue
                    args = call["args"]
                    if _out_of_int64(args):
                        failures.append(
                            f"tool 선택 LLM 실패 ({call['name']}): "
                            "인자가 64비트 정수 범위를 벗어나거나 순환 참조를 포함합니다"
                        )
                        continue
                    try:
                        # 실행 단계에서 호출을 비교할 때도 같은 JSON 형식으로 변환한다.
                        json.dumps(args, sort_keys=True, ensure_ascii=False)
                    except (TypeError, ValueError, RecursionError):
                        failures.append(f"tool 선택 LLM 실패 ({call['name']}): 인자를 JSON으로 저장할 수 없습니다")
                        continue
                    # The minimal fallback message must also fit the checkpoint serializer.
                    if not _can_checkpoint(AIMessage(content="", tool_calls=[call])):
                        failures.append(f"tool 선택 LLM 실패 ({call['name']}): 인자를 체크포인트에 저장할 수 없습니다")
                        continue
                    kept.append(call)
                selection = response
            except Exception as exc:
                failures.append(f"tool 선택 LLM 실패: {str(exc) or type(exc).__name__}")

        remaining = max_steps - state["step_count"]
        detail_reserve = int(detail_ids is None or bool(detail_ids))
        selected = _budget_calls(kept, required, pending, attempted, remaining, detail_reserve)
        calls = [{**call, "id": call["id"] or uuid4().hex} for call in selected]
        try:
            selection = _checkpoint_selection(selection, calls, failures)
        except Exception as exc:
            failures.append(f"tool 선택 LLM 실패: {str(exc) or type(exc).__name__}")
            selection = AIMessage(content="", tool_calls=calls)

        source = "llm"
        supplemented_tools = []
        if not calls and (pending or state["intent"] == "check_draft"):
            rule_calls, rule_failures = _rule_calls(state, pending, detail_ids or [])
            failures.extend(rule_failures)
            rule_calls = rule_calls[:remaining]
            if rule_calls:
                source = "rules"
                supplemented_tools = [name for name, _ in rule_calls]
                selection = AIMessage(content="", additional_kwargs={"source": source}, tool_calls=[
                    {"name": name, "args": args, "id": f"rules-{uuid4().hex}"} for name, args in rule_calls
                ])

        if selection.id is not None and any(message.id == selection.id for message in state["messages"]):
            selection = selection.model_copy(update={"id": uuid4().hex})

        failures = [failure for i, failure in enumerate(failures)
                    if failure not in state["failures"] and failure not in failures[:i]]
        _log(state, "select_tool", source=source, tools=[call["name"] for call in selection.tool_calls],
             supplemented_tools=supplemented_tools, skipped_tools=skipped_tools)
        return {"messages": [selection], "failures": failures}

    async def execute_calls(state, calls, *, source):
        seen = state["seen_calls"].copy()
        counts = state["call_counts"].copy()
        messages = []
        pending = set(_required(state)).difference(state["tools_used"], _rule_attempts(state))
        target = state.get("post_id") if state["intent"] == "thread_summary" else None
        detail_ids = _pending_related_ids(state, _related_ids(state, ctx.min_score)) if source == "llm" else []
        reserve_detail = detail_ids is None or bool(detail_ids)
        for call in calls:
            name, args = call["name"], call["args"]
            signature = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
            rule_attempt = source == "rules" and name in pending
            requested = args.get("post_id")
            if signature in seen and not rule_attempt:
                response = _error("blocked", f"같은 호출 반복 차단: {name}")
            elif counts.get(name, 0) >= TOOL_LIMIT:
                response = _error("blocked", f"tool 별 상한({TOOL_LIMIT}회) 차단: {name}")
            elif source == "llm" and name in pending and counts.get(name, 0) == TOOL_LIMIT - 1:
                response = _error("blocked", f"규칙 재시도 몫을 남기기 위해 호출 차단: {name}")
            elif (name == "get_post" and reserve_detail and requested not in (detail_ids or [])
                  and counts.get(name, 0) == TOOL_LIMIT - 1):
                response = _error("blocked", "관련 글 상세 조회 몫을 남기기 위해 호출 차단: get_post")
            else:
                seen.add(signature)
                counts[name] = counts.get(name, 0) + 1
                checks_target = target is not None and name in ("get_post", "summarize_thread")
                if checks_target and (type(requested) is not int or requested != target):
                    response = _wrong_target(target, requested)
                else:
                    response = await _tool_response(by_name, call)
                    if checks_target and response["ok"]:
                        result = response["result"]
                        key = "id" if name == "get_post" else "post_id"
                        actual = result.get(key) if isinstance(result, dict) else None
                        if type(actual) is not int or actual != target:
                            response = _wrong_target(target, actual)
            if rule_attempt or response["ok"]:
                pending.discard(name)
            messages.append(ToolMessage(
                content=json.dumps(response, ensure_ascii=False), name=name, tool_call_id=call["id"],
                status="success" if response["ok"] else "error",
            ))
        _log(state, "run_tools", args=json.dumps([call["args"] for call in calls], ensure_ascii=False)[:200])
        return {
            "messages": messages, "seen_calls": seen, "call_counts": counts,
            "step_count": state["step_count"] + len(calls),
        }

    async def run_tools(state):
        selection = state["messages"][-1]
        return await execute_calls(state, selection.tool_calls, source=selection.additional_kwargs.get("source", "llm"))

    def record_results(state, selection, messages, step_count):
        source = selection.additional_kwargs.get("source", "llm")
        steps, failures = [], []
        tools_used = state["tools_used"].copy()
        for call, message in zip(selection.tool_calls, messages, strict=True):
            response = json.loads(message.content)
            name, ok = call["name"], response["ok"]
            summary = "성공" if ok else response["error"]["message"]
            steps.append({
                "n": len(state["steps"]) + len(steps) + 1, "tool": name, "args": call["args"],
                "ok": ok, "summary": summary, "source": source,
            })
            if not ok:
                failures.append(f"{name}: {summary}")
            elif name not in tools_used:
                tools_used.append(name)
        if step_count >= max_steps and (
            state["failures"] or failures or any(name not in tools_used for name in _required(state))
        ):
            failures.append(f"최대 반복({max_steps}회)에 도달해 멈췄습니다")
        _log(state, "check_result", step_count=step_count)
        return {"steps": steps, "failures": failures, "tools_used": tools_used}

    def check_result(state):
        messages = state["messages"]
        index = next(i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], AIMessage))
        return record_results(state, messages[index], messages[index + 1:], state["step_count"])

    async def compose(state):
        update = {}
        if composer.needs_search_fallback(state) and state["step_count"] < max_steps:
            # rag_ask 가 실패한 질문은 search_posts 후보라도 답변에 싣는다.
            keyword = extract_keyword(state["request"])
            if keyword is None:
                update["failures"] = ["검색에 사용할 핵심어가 없습니다"]
            else:
                call = {"name": "search_posts", "args": {"keyword": keyword}, "id": f"rules-{uuid4().hex}"}
                selection = AIMessage(content="", additional_kwargs={"source": "rules"}, tool_calls=[call])
                update = await execute_calls(state, selection.tool_calls, source="rules")
                update.update(record_results(state, selection, update["messages"], update["step_count"]))
                update["messages"] = [selection, *update["messages"]]
        merged = {**state, **update}
        merged["messages"] = [*state["messages"], *update.get("messages", [])]
        merged["failures"] = [*state["failures"], *update.get("failures", [])]
        composed = composer.compose_answer(merged, model, ctx.min_score)
        update["result"], update["answer"] = composed["result"], composed["answer"]
        update["failures"] = [*update.get("failures", []), *composed["failures"]]
        merged = {**merged, "failures": [*merged["failures"], *composed["failures"]]}
        _log(state, "compose")
        _log_final(merged, "compose")
        return update

    graph = StateGraph(AgentState)
    graph.add_node("classify", classify)
    graph.add_node("select_tool", select_tool)
    graph.add_node("run_tools", run_tools)
    graph.add_node("check_result", check_result)
    graph.add_node("compose", compose)
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "select_tool")
    graph.add_conditional_edges(
        "select_tool", lambda state: "tool 호출 있음" if state["messages"][-1].tool_calls else "tool 호출 없음",
        {"tool 호출 있음": "run_tools", "tool 호출 없음": "compose"},
    )
    graph.add_edge("run_tools", "check_result")
    graph.add_conditional_edges(
        "check_result", lambda state: "max_steps 도달" if state["step_count"] >= max_steps else "계속",
        {"max_steps 도달": "compose", "계속": "select_tool"},
    )
    graph.add_edge("compose", END)
    return graph.compile(checkpointer=checkpointer)


async def run_graph(
    request: str, draft: Draft | None, mode: str | None, post_id: int | None,
    ctx: ToolContext, model, max_steps=6, *, model_error=NO_CHAT_MODEL,
) -> AgentState:
    @tool
    def rag_ask(question: str) -> str:
        """게시글 근거를 검색해 질문에 답합니다."""
        result = ask.answer_question(question, ctx.index_path, ctx.embed, ctx.generate, min_score=ctx.min_score)
        return json.dumps({"ok": True, "result": result}, ensure_ascii=False)

    state: AgentState = {
        "run_id": uuid4().hex, "request": request, "draft": draft, "mode": mode, "post_id": post_id,
        "messages": [HumanMessage(content=request)], "steps": [], "tools_used": [], "failures": [],
        "call_counts": {}, "seen_calls": set(), "step_count": 0,
        "result": {}, "answer": "", "model_error": model_error,
    }
    config = {"configurable": {"thread_id": state["run_id"]}, "recursion_limit": 4 * max_steps + 10}
    async with open_session(ctx, caller="agent") as session:
        tools = await load_mcp_tools(session)
        graph = build_graph([*tools, rag_ask], model, ctx, max_steps, checkpointer=InMemorySaver())
        try:
            return await graph.ainvoke(state, config)
        except GraphRecursionError:
            checkpoint = await graph.aget_state(config)
            latest = {**state, **checkpoint.values}
            reason = "그래프 반복 상한 초과"
            latest["failures"] = [*latest["failures"], reason]
            latest["answer"] = composer.append_footer(reason, latest["tools_used"], latest["failures"])
            _log_final(latest, "run_graph")
            return latest
