import json
import logging
import os
from pathlib import Path
from uuid import uuid4

from flask import current_app, has_app_context
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph

from app import _AI_DEFAULTS, db, llm, repo
from app.agent import compose as composer
from app.agent.intent import extract_keyword, route
from app.agent.slots import empty_slots, slot_for_call
from app.agent.state import AgentState, Draft, NO_CHAT_MODEL
from app.mcp.client import open_session
from app.mcp.registry import ToolContext
from app.rag import ask, store


logger = logging.getLogger(__name__)
TOOL_LIMIT = 3
# Tool 입력 모델은 1~2단으로 평평하다. 32단이면 충분하고 플랫폼별 재귀 한도보다
# 훨씬 낮아 json.dumps가 재귀 한도에 닿기 전에 같은 기준으로 거부할 수 있다.
MAX_TOOL_ARG_DEPTH = 32


class _GraphState(AgentState, total=False):
    blocked_slot_tools: dict[str, set[str]]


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


def _log_final(state, node, min_score):
    _log(
        state, node, kind="final", intent=state.get("intent"), route_source=state.get("route_source"),
        tools_used=state["tools_used"], failures=state["failures"], iterations=state["iterations"],
        empty_slots=[slot["label"] for slot in empty_slots(state, min_score)],
    )


def _open_slots(state, min_score):
    return [slot for slot in empty_slots(state, min_score) if slot["key"] not in state["unfillable"]]


def _new_failures(existing, failures):
    return [failure for failure in dict.fromkeys(failures) if failure not in existing]


def _slot_notice(slots, failures, remaining):
    recent = "; ".join(" ".join(failure.split()) for failure in failures) or "없음"
    return HumanMessage(content="\n".join([
        "[빈 칸 알림]",
        *(f"- {slot['label']}: {slot['hint']}" for slot in slots),
        f"최근 실패: {recent}",
        f"남은 반복: {remaining}회",
        "필요한 tool 을 호출하세요. 더 할 수 없으면 tool 호출 없이 끝내세요.",
    ]))


def _arg_depth(value: object, limit: int) -> int:
    max_depth = 0
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, dict):
            children = item.values()
        elif isinstance(item, (list, tuple, set, frozenset)):
            children = item
        else:
            continue
        if depth > limit:
            return limit + 1
        max_depth = max(max_depth, depth)
        stack.extend((child, depth + 1) for child in children)
    return max_depth


def _valid_calls(response):
    failures = []
    for invalid in response.invalid_tool_calls:
        name = invalid.get("name") or "이름 없음"
        reason = invalid.get("error") or "tool 호출 인자를 해석할 수 없습니다"
        failures.append(f"tool 선택 LLM 실패 ({name}): {reason}")

    calls = []
    for call in response.tool_calls:
        if _arg_depth(call["args"], MAX_TOOL_ARG_DEPTH) > MAX_TOOL_ARG_DEPTH:
            failures.append(
                f"tool 선택 LLM 실패 ({call['name']}): 인자 중첩이 {MAX_TOOL_ARG_DEPTH}단을 넘습니다"
            )
            continue
        try:
            json.dumps(call["args"], sort_keys=True, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            failures.append(f"tool 선택 LLM 실패 ({call['name']}): 인자를 JSON으로 저장할 수 없습니다")
            continue
        calls.append({**call, "id": call["id"] or uuid4().hex})
    return calls, failures


def _error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


def _wrong_target(target, actual):
    return _error("target_mismatch", f"대상 글 번호 {target}와 일치하지 않습니다 (실제: {actual})")


def _fallback_search_keyword(request):
    return extract_keyword(request) or request.strip()[:100]


def _fallback_tool(state):
    intent, request = state["intent"], state["request"]
    if intent == "rag_qa":
        return "rag_ask", {"question": request}
    post_id = state.get("post_id")
    if intent == "thread_summary" and post_id is not None:
        return "get_post", {"post_id": post_id}
    if intent in ("check_draft", "duplicate_check", "writing_help"):
        draft = state.get("draft") or {}
        body = draft.get("body", "")
        args = {"body": body if body.strip() else request}
        if title := draft.get("title"):
            args["title"] = title
        return ("suggest_tags" if intent == "writing_help" else "detect_duplicate"), args
    keyword = _fallback_search_keyword(request)
    return "search_posts", {"keyword": keyword} if keyword else None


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


def build_graph(tools, model, ctx: ToolContext, max_steps=8):
    by_name = {item.name: item for item in tools}

    def classify(state):
        decision = route(state, model)
        _log(
            state, "classify", request=state["request"][:200],
            intent=decision["intent"], route_source=decision["route_source"],
        )
        return decision

    async def select_tool(state):
        remaining = max_steps - state["iterations"]
        attempts = state["attempts"]
        slots = _open_slots(state, ctx.min_score)
        messages, calls, failures = [], [], []
        selection = "end"
        selection_failed = False
        remind = False
        if remaining > 0:
            selection_failed = True
            try:
                if model is None:
                    raise llm.LLMError(state.get("model_error", NO_CHAT_MODEL))
                goals = "\n".join(f"- {slot['label']} — {slot['hint']}" for slot in slots)
                prompt = SystemMessage(content=(
                    "게시판 도우미입니다. 결과를 확인하며 필요한 tool을 고르고, 완료하면 tool 호출 없이 끝내세요.\n"
                    "본문 인자는 초안 본문을 사용하고, 초안 본문이 없으면 요청을 사용하세요.\n"
                    f"요청 유형: {state['intent']}\n채워야 할 출력 칸:\n{goals}\n"
                    f"대상 글 번호: {state.get('post_id')}\n"
                    f"초안: {json.dumps(state.get('draft'), ensure_ascii=False)}"
                ))
                response = await model.bind_tools(tools).ainvoke([prompt, *state["messages"]])
                selection_failed = False
                calls, failures = _valid_calls(response)
                attempts += len(failures)
                if calls or not failures:
                    content = response.content
                    if failures and isinstance(content, list):
                        content = [
                            block for block in content
                            if not isinstance(block, dict) or block.get("type") != "function_call_signature"
                        ]
                    response = response.model_copy(update={
                        "content": content, "tool_calls": calls, "invalid_tool_calls": [],
                    })
                    if response.id is not None and any(m.id == response.id for m in state["messages"]):
                        response = response.model_copy(update={"id": uuid4().hex})
                    messages.append(response)
                if calls:
                    selection = "tools"
                elif failures:
                    selection = "invalid"
            except Exception as exc:
                failures.append(f"tool 선택 LLM 실패: {str(exc) or type(exc).__name__}")

            remind = selection == "end" and bool(slots) and not state["reminded"]
            if remind:
                messages.append(_slot_notice(slots, failures or state["recent_failures"], remaining))

        _log(state, "select_tool", tools=[call["name"] for call in calls], selection=selection, reminder=remind)
        return {
            "messages": messages, "selection": selection, "selection_failed": selection_failed,
            "reminder_pending": remind, "attempts": attempts,
            "reminded": state["reminded"] or remind, "recent_failures": failures,
            "failures": _new_failures(state["failures"], failures),
        }

    async def execute_calls(state, calls, source):
        seen = state["seen_calls"].copy()
        counts = state["call_counts"].copy()
        unfillable = state["unfillable"].copy()
        blocked_slot_tools = state.get("blocked_slot_tools", {}).copy()
        tools_used = state["tools_used"].copy()
        steps = state["steps"].copy()
        messages, failures = [], []
        target = state.get("post_id") if state["intent"] == "thread_summary" else None
        current = {**state, "steps": steps}
        for call in calls:
            name, args = call["name"], call["args"]
            slot = slot_for_call(current, ctx.min_score, name, args)
            signature = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
            requested = args.get("post_id")
            if signature in seen:
                response = _error("blocked", f"같은 호출 반복 차단: {name}")
            elif counts.get(name, 0) >= TOOL_LIMIT:
                response = _error("blocked", f"tool 별 상한({TOOL_LIMIT}회) 차단: {name}")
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

            ok = response["ok"]
            summary = "성공" if ok else response["error"]["message"]
            if ok:
                if name not in tools_used:
                    tools_used.append(name)
            else:
                code = response["error"]["code"]
                if slot is not None and code in ("blocked", "not_found"):
                    blocked = blocked_slot_tools.get(slot["key"], set()) | {name}
                    blocked_slot_tools[slot["key"]] = blocked
                    remaining_tools = [
                        tool_name for tool_name in slot["tools"]
                        if tool_name not in blocked and counts.get(tool_name, 0) < TOOL_LIMIT
                    ]
                    if remaining_tools:
                        summary += f" (이 칸({slot['label']})은 {', '.join(remaining_tools)} 로 채울 수 있음)"
                    else:
                        summary += f" (이 칸({slot['label']})은 더 시도할 수 없음)"
                        unfillable[slot["key"]] = summary
                        if state["intent"] == "check_draft" and slot["key"] == "duplicate":
                            unfillable["detail"] = summary
                    response["error"]["message"] = summary
                reason = f"{code}: {summary}" if source == "fallback" and code == "invalid_input" else summary
                failures.append(f"{name}: {reason}")
            messages.append(ToolMessage(
                content=json.dumps(response, ensure_ascii=False), name=name, tool_call_id=call["id"],
                status="success" if ok else "error",
            ))
            steps.append({
                "n": len(steps) + 1, "tool": name, "args": args,
                "ok": ok, "summary": summary, "source": source, "result": response.get("result") if ok else None,
            })

        return {
            "messages": messages, "seen_calls": seen, "call_counts": counts, "unfillable": unfillable,
            "blocked_slot_tools": blocked_slot_tools,
            "steps": steps[len(state["steps"]):],
            "attempts": state["attempts"] + len(calls),
            "tools_used": tools_used, "failures": _new_failures(state["failures"], failures),
            "recent_failures": [*state["recent_failures"], *dict.fromkeys(failures)],
        }

    async def run_tools(state):
        calls = state["messages"][-1].tool_calls
        updates = await execute_calls(state, calls, "llm")
        _log(state, "run_tools", args=json.dumps([call["args"] for call in calls], ensure_ascii=False)[:200])
        return {**updates, "iterations": state["iterations"] + 1}

    async def run_fallback_call(state, name, args):
        call = {"id": uuid4().hex, "name": name, "args": args}
        call_message = AIMessage(content="", tool_calls=[call])
        updates = await execute_calls(state, call_message.tool_calls, "fallback")
        updates["messages"].insert(0, call_message)
        _log(state, "fallback", tool=name, args=json.dumps([args], ensure_ascii=False)[:200],
             ok=updates["steps"][0]["ok"])
        return updates

    async def fallback(state):
        name, args = _fallback_tool(state)
        if args is None:
            reason = "기본 tool 을 부를 인자가 없습니다"
            _log(state, "fallback", tool=name, args=None, ok=False, reason=reason)
            return {"failures": _new_failures(state["failures"], [reason])}

        updates = await run_fallback_call(state, name, args)
        if name != "rag_ask" or updates["steps"][0]["ok"]:
            return updates

        keyword = _fallback_search_keyword(state["request"])
        if not keyword.strip():
            reason = "검색어가 비어 있어 부르지 않았습니다"
            _log(state, "fallback", tool="search_posts", args=None, ok=False, reason=reason)
            failures = _new_failures(state["failures"] + updates["failures"], [f"search_posts: {reason}"])
            return {**updates, "failures": updates["failures"] + failures}

        accumulated_fields = ("messages", "steps", "failures")
        current = {
            **state, **updates,
            **{field: state[field] + updates[field] for field in accumulated_fields},
        }
        search_updates = await run_fallback_call(current, "search_posts", {"keyword": keyword})
        return {
            **search_updates,
            **{field: updates[field] + search_updates[field] for field in accumulated_fields},
        }

    def check_result(state):
        iterations = state["iterations"] + (state["selection"] == "invalid")
        unfillable = state["unfillable"].copy()
        slots, failures = [], []
        for slot in _open_slots(state, ctx.min_score):
            blocked = state.get("blocked_slot_tools", {}).get(slot["key"], set())
            at_limit = [name for name in slot["tools"] if state["call_counts"].get(name, 0) >= TOOL_LIMIT]
            if not all(name in blocked or name in at_limit for name in slot["tools"]):
                slots.append(slot)
                continue
            exhausted = ", ".join(at_limit)
            reason = f"tool 별 상한({TOOL_LIMIT}회)에 닿아 더 시도할 수 없음: {exhausted}"
            unfillable[slot["key"]] = reason
            failures.append(reason)

        recent = [*state["recent_failures"], *_new_failures(state["recent_failures"], failures)]
        _log(state, "check_result", iterations=iterations)
        messages = []
        if slots and iterations < max_steps:
            messages.append(_slot_notice(slots, recent, max_steps - iterations))
        return {
            "iterations": iterations, "messages": messages, "unfillable": unfillable,
            "failures": _new_failures(state["failures"], failures), "recent_failures": recent,
        }

    def compose(state):
        failures = []
        if state["iterations"] >= max_steps and _open_slots(state, ctx.min_score):
            failures.append(f"최대 반복({max_steps}회)에 도달해 멈췄습니다")
        failures.extend(f"{slot['label']}: 확인하지 못함" for slot in empty_slots(state, ctx.min_score))
        failures = _new_failures(state["failures"], failures)
        merged = {**state, "failures": [*state["failures"], *failures]}
        composed = composer.compose_answer(merged, model, ctx.min_score)
        fallback_steps = [step for step in state["steps"] if step["source"] == "fallback"]
        if fallback_steps:
            if successful := next((step["tool"] for step in fallback_steps if step["ok"]), None):
                notice = f"모델을 쓸 수 없어 기본 tool({successful})로 대신했습니다."
            else:
                names = ", ".join(step["tool"] for step in fallback_steps)
                notice = f"모델을 쓸 수 없어 기본 tool({names})을 시도했지만 실패했습니다."
            composed["answer"] = f"{notice}\n{composed['answer']}"
        compose_failures = _new_failures(merged["failures"], composed["failures"])
        _log(state, "compose")
        _log_final({**merged, "failures": [*merged["failures"], *compose_failures]}, "compose", ctx.min_score)
        return {**composed, "failures": [*failures, *compose_failures]}

    def after_selection(state):
        if state["reminder_pending"]:
            return "다시 알림"
        if state["selection"] == "end" and state["selection_failed"] and state["attempts"] == 0:
            return "기본 tool"
        return {"tools": "tool 호출 있음", "invalid": "인자 오류만", "end": "끝"}[state["selection"]]

    def after_check(state):
        if state["iterations"] < max_steps and _open_slots(state, ctx.min_score):
            return "빈 칸 있음"
        return "완료 또는 상한"

    graph = StateGraph(_GraphState)
    graph.add_node("classify", classify)
    graph.add_node("select_tool", select_tool)
    graph.add_node("run_tools", run_tools)
    graph.add_node("check_result", check_result)
    graph.add_node("fallback", fallback)
    graph.add_node("compose", compose)
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "select_tool")
    graph.add_conditional_edges(
        "select_tool", after_selection,
        {
            "tool 호출 있음": "run_tools", "인자 오류만": "check_result", "다시 알림": "select_tool",
            "기본 tool": "fallback", "끝": "compose",
        },
    )
    graph.add_edge("run_tools", "check_result")
    graph.add_conditional_edges(
        "check_result", after_check, {"빈 칸 있음": "select_tool", "완료 또는 상한": "compose"},
    )
    graph.add_edge("fallback", "compose")
    graph.add_edge("compose", END)
    return graph.compile()


async def run_graph(
    request: str, draft: Draft | None, mode: str | None, post_id: int | None,
    ctx: ToolContext, model, max_steps=8, *, model_error=NO_CHAT_MODEL,
) -> AgentState:
    @tool
    def rag_ask(question: str) -> str:
        """게시글 근거를 검색해 질문에 답합니다."""
        result = ask.answer_question(question, ctx.database_url, ctx.embed, ctx.generate, min_score=ctx.min_score)
        return json.dumps({"ok": True, "result": result}, ensure_ascii=False)

    state: AgentState = {
        "run_id": uuid4().hex, "request": request, "draft": draft, "mode": mode, "post_id": post_id,
        "messages": [HumanMessage(content=request)], "steps": [], "tools_used": [], "failures": [],
        "call_counts": {}, "seen_calls": set(), "iterations": 0, "attempts": 0, "unfillable": {},
        "reminded": False, "selection_failed": False, "recent_failures": [],
        "result": {}, "answer": "", "model_error": model_error,
    }
    config = {"recursion_limit": 4 * max_steps + 10}
    latest = state
    async with open_session(ctx, caller="agent") as session:
        tools = await load_mcp_tools(session)
        graph = build_graph([*tools, rag_ask], model, ctx, max_steps)
        try:
            async for latest in graph.astream(state, config, stream_mode="values"):
                pass
        except GraphRecursionError:
            reason = "그래프 반복 상한 초과"
            latest["failures"] = [*latest["failures"], reason]
            fallback_tools = {step["tool"] for step in latest["steps"] if step["ok"] and step["source"] == "fallback"}
            latest["answer"] = composer.append_footer(reason, latest["tools_used"], latest["failures"], fallback_tools)
            _log_final(latest, "run_graph", ctx.min_score)
    return latest
