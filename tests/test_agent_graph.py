import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph

from app import llm
from app.agent import graph as graph_module
from app.agent.graph import build_graph, run_graph
from app.mcp import registry
from app.mcp.registry import context_from_app
from app.rag.ask import answer_question
from scripts import agent_graph
from tests.fakes import FakeToolModel, SAMPLE_POSTS, fake_embed, fake_generate_factory, make_index, seed_sample_posts


@pytest.fixture
def ctx(app):
    ctx = replace(context_from_app(app), embed=fake_embed, generate=fake_generate_factory("가짜 답변"))
    seed_sample_posts(ctx.db_path)
    make_index(SAMPLE_POSTS, ctx.index_path)
    with app.app_context():
        yield ctx


def tool_calls(*calls):
    return AIMessage(content="", tool_calls=[
        {"id": call_id, "name": name, "args": args} for call_id, name, args in calls
    ])


def run(ctx, *responses, intent="thread_summary", request="게시판 요청", draft=None, mode=None, post_id=None, **kwargs):
    decisions = [] if mode == "check" else [{"intent": intent}]
    model = FakeToolModel(messages=iter([*decisions, *responses]))
    state = asyncio.run(run_graph(request, draft, mode, post_id, ctx, model, **kwargs))
    return state, model


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]


def tool_result(message):
    assert isinstance(message, ToolMessage)
    return json.loads(message.text)


def test_graph_shape_and_mermaid(ctx, capsys):
    diagram = build_graph([], None, ctx).get_graph()
    assert set(diagram.nodes) == {
        "__start__", "classify", "select_tool", "run_tools", "check_result", "compose", "__end__",
    }
    assert {(edge.source, edge.target, edge.conditional) for edge in diagram.edges} == {
        ("__start__", "classify", False),
        ("classify", "select_tool", False),
        ("select_tool", "run_tools", True),
        ("select_tool", "compose", True),
        ("run_tools", "check_result", False),
        ("check_result", "select_tool", True),
        ("check_result", "compose", True),
        ("compose", "__end__", False),
    }
    agent_graph.main()
    mermaid = capsys.readouterr().out.strip()
    assert mermaid == diagram.draw_mermaid().strip()
    assert {edge.data for edge in diagram.edges if edge.conditional} == {
        "tool 호출 있음", "tool 호출 없음", "max_steps 도달", "계속",
    }


def test_get_post_runs_over_mcp(ctx):
    state, model = run(ctx, tool_calls(("get-1", "get_post", {"post_id": 1})), "끝", request="요약해줘")
    assert state["tools_used"] == ["get_post"]
    assert state["step_count"] == len(state["steps"]) == 1
    assert len(model.calls) == 3
    entry, = read_jsonl(ctx.tool_log_path)
    assert (entry["caller"], entry["tool"], entry["ok"]) == ("agent", "get_post", True)
    message = model.calls[2]["input"][-1]
    assert tool_result(message) == {"ok": True, "result": SAMPLE_POSTS[0]}
    assert message.tool_call_id == "get-1"


def test_repeat_calls_are_blocked_and_count_toward_six_steps(ctx):
    responses = [tool_calls((f"get-{i}", "get_post", {"post_id": 1})) for i in range(8)]
    state, model = run(ctx, *responses, request="TCP 댓글 흐름 정리해줘")
    assert len(model.calls) == 7  # Router and six selection turns.
    assert state["step_count"] == 6
    assert [step["n"] for step in state["steps"]] == list(range(1, 7))
    assert [step["ok"] for step in state["steps"]] == [True, False, False, False, False, True]
    assert state["tools_used"] == ["get_post", "search_posts"]
    assert state["failures"] == ["get_post: 같은 호출 반복 차단: get_post"] * 4 + [
        "최대 반복(6회)에 도달해 멈췄습니다",
        "게시글 번호가 필요합니다",
    ]
    assert [entry["tool"] for entry in read_jsonl(ctx.tool_log_path)] == ["get_post", "search_posts"]
    assert tool_result(state["messages"][-3]) == {
        "ok": False, "error": {"code": "blocked", "message": "같은 호출 반복 차단: get_post"},
    }


def test_per_tool_limit_and_tools_used_order(ctx):
    state, _ = run(ctx, tool_calls(
        ("get-1", "get_post", {"post_id": 1}),
        ("ask", "rag_ask", {"question": "프로세스"}),
        ("get-2", "get_post", {"post_id": 2}),
        ("get-3", "get_post", {"post_id": 3}),
        ("get-4", "get_post", {"post_id": 4}),
        ("missing", "unknown_tool", {}),
        ("over-budget", "search_posts", {"keyword": "TCP"}),
    ), intent="rag_qa")
    assert state["tools_used"] == ["get_post", "rag_ask"]
    assert state["step_count"] == len(state["steps"]) == 5
    assert state["failures"][0] == "get_post: tool 별 상한(3회) 차단: get_post"
    assert [entry["tool"] for entry in read_jsonl(ctx.tool_log_path)] == [
        "get_post", "get_post", "get_post",
    ]
    assert [message.tool_call_id for message in state["messages"] if isinstance(message, ToolMessage)] == [
        "get-1", "ask", "get-2", "get-3", "get-4",
    ]


@pytest.mark.parametrize(("keywords", "max_steps", "block_reason"), [
    (["TCP"], 4, "같은 호출 반복 차단: search_posts"),
    (["DNS", "RAG", "BFS"], 6, "tool 별 상한(3회) 차단: search_posts"),
])
def test_compose_fallback_shares_attempt_limits(ctx, monkeypatch, keywords, max_steps, block_reason):
    searched = []

    def failed_search(inputs, _ctx):
        searched.append(inputs.keyword)
        raise llm.LLMError("검색 서버 오류\n재시도 가능")

    spec = registry._TOOLS["search_posts"]
    monkeypatch.setitem(registry._TOOLS, "search_posts", replace(spec, handler=failed_search))
    ctx = replace(ctx, index_path=Path(ctx.index_path) / "missing")
    calls = [("ask", "rag_ask", {"question": "TCP 찾아줘"})]
    calls.extend((keyword, "search_posts", {"keyword": keyword}) for keyword in keywords)
    state, _ = run(ctx, tool_calls(*calls), "끝", intent="rag_qa", request="TCP 찾아줘", max_steps=max_steps)

    assert searched == keywords
    assert state["step_count"] == len(state["steps"]) == max_steps
    assert state["call_counts"]["search_posts"] == len(keywords)
    retry = state["steps"][-2]
    assert (retry["tool"], retry["source"], retry["ok"]) == ("rag_ask", "rules", False)
    assert state["steps"][-1] == {
        "n": max_steps, "tool": "search_posts", "args": {"keyword": "TCP"},
        "ok": False, "source": "rules", "summary": block_reason,
    }
    assert tool_result(state["messages"][-1])["error"]["code"] == "blocked"
    assert state["tools_used"] == []
    assert state["failures"][-2:] == [
        f"search_posts: {block_reason}", f"최대 반복({max_steps}회)에 도달해 멈췄습니다",
    ]
    footer = state["answer"].splitlines()[-1]
    assert footer.startswith("실패한 단계: ")
    assert "검색 서버 오류 재시도 가능" in footer
    assert state["failures"][-1] in footer


@pytest.mark.parametrize("max_steps", [1, 2, 3])
def test_compose_fallback_respects_max_steps(ctx, max_steps):
    ctx = replace(ctx, index_path=Path(ctx.index_path) / "missing")
    state, _ = run(ctx, tool_calls(("ask", "rag_ask", {"question": "TCP 찾아줘"})), "끝",
                   intent="rag_qa", request="TCP 찾아줘", max_steps=max_steps)

    assert state["step_count"] == len(state["steps"]) == max_steps
    assert [step["tool"] for step in state["steps"]] == ["rag_ask"] * min(max_steps, 2) + (
        ["search_posts"] if max_steps == 3 else []
    )
    assert state["tools_used"] == (["search_posts"] if max_steps == 3 else [])
    entries = read_jsonl(ctx.tool_log_path) if Path(ctx.tool_log_path).exists() else []
    assert [entry["tool"] for entry in entries] == state["tools_used"]
    assert state["failures"][-1] == f"최대 반복({max_steps}회)에 도달해 멈췄습니다"
    assert state["failures"][-1] in state["answer"].splitlines()[-1]


def test_failed_mcp_tool_result_is_passed_to_the_next_selection(ctx):
    state, model = run(
        ctx, tool_calls(("missing", "get_post", {"post_id": 999})), "끝",
        intent="thread_summary", request="요약해줘",
    )
    assert state["failures"][0] == "get_post: 게시글을 찾을 수 없습니다"
    assert state["tools_used"] == []
    message = model.calls[2]["input"][-1]
    assert tool_result(message) == {
        "ok": False, "error": {"code": "not_found", "message": "게시글을 찾을 수 없습니다"},
    }
    assert message.tool_call_id == "missing"
    assert message.status == "error"


@pytest.mark.parametrize("first_response", ["끝", RuntimeError("가짜 모델 오류")])
def test_rules_supplement_writing_help(ctx, first_response):
    draft = {"title": SAMPLE_POSTS[1]["title"], "body": SAMPLE_POSTS[1]["body"]}
    state, _ = run(
        ctx, first_response, RuntimeError("그다음 모델 오류"), intent="writing_help", draft=draft,
    )
    assert state["tools_used"] == ["suggest_tags"]
    step, = state["steps"]
    assert step["source"] == "rules"
    assert step["args"] == draft
    expected = ["tool 선택 LLM 실패: 그다음 모델 오류"]
    if isinstance(first_response, RuntimeError):
        expected.insert(0, "tool 선택 LLM 실패: 가짜 모델 오류")
    assert state["failures"][:len(expected)] == expected
    assert [item.split(":")[0] for item in state["failures"][len(expected):]] == ["답변 작성 LLM 실패"]


def test_unsuccessful_rules_supplement_is_attempted_once(ctx, tmp_path):
    ctx = replace(ctx, index_path=tmp_path / "missing")
    state, _ = run(ctx, "끝", "역시 끝", intent="writing_help")
    step, = state["steps"]
    assert (step["tool"], step["source"], step["ok"]) == ("suggest_tags", "rules", False)


def test_failed_required_tool_is_retried_once_even_with_same_args(ctx, app, monkeypatch):
    body = SAMPLE_POSTS[0]["body"]
    attempts = []

    def failed_tags(inputs, _ctx):
        attempts.append(inputs.body)
        raise llm.LLMError("태그 생성 실패")

    spec = registry._TOOLS["suggest_tags"]
    monkeypatch.setitem(registry._TOOLS, "suggest_tags", replace(spec, handler=failed_tags))
    state, _ = run(ctx, tool_calls(("tags", "suggest_tags", {"body": body})), "끝",
                   tool_calls(("tags-again", "suggest_tags", {"body": "새 인자"})),
                   {"improved_title": "새 제목", "message": "점검했습니다."},
                   intent="writing_help", draft={"body": body})

    assert attempts == [body, body]
    assert [(step["source"], step["ok"]) for step in state["steps"]] == [("llm", False), ("rules", False)]
    assert state["step_count"] == len(state["steps"]) == 2
    assert state["failures"] == ["suggest_tags: 태그 생성 실패"] * 2
    selections = [entry for entry in read_jsonl(app.config["AGENT_LOG_PATH"]) if entry["node"] == "select_tool"]
    assert selections[-1]["tools"] == []
    assert selections[-1]["skipped_tools"] == ["suggest_tags"]


def test_step_limit_reports_missing_required_tool_even_without_tool_errors(ctx):
    state, _ = run(ctx, "끝", intent="thread_summary", post_id=1, max_steps=1)

    assert state["step_count"] == 1
    assert state["tools_used"] == ["get_post"]
    assert state["failures"] == ["최대 반복(1회)에 도달해 멈췄습니다"]


def test_step_limit_does_not_report_failure_when_all_required_tools_succeed(ctx):
    state, _ = run(ctx, "끝", {"improved_title": "새 제목", "message": "점검했습니다."},
                   intent="writing_help", draft={"body": SAMPLE_POSTS[1]["body"]}, max_steps=1)

    assert state["step_count"] == 1
    assert state["tools_used"] == ["suggest_tags"]
    assert state["failures"] == []


def test_failed_required_tool_keeps_retry_budget_when_model_keeps_calling_it(ctx):
    responses = [tool_calls((f"bad-{i}", "suggest_tags", {"title": f"bad-{i}"})) for i in range(8)]
    state, _ = run(ctx, *responses, intent="writing_help", draft={"body": SAMPLE_POSTS[1]["body"]})

    assert state["step_count"] <= 6
    attempts = [step for step in state["steps"] if step["source"] == "rules"]
    assert [(step["tool"], step["ok"]) for step in attempts] == [("suggest_tags", True)]


@pytest.mark.parametrize("min_score", [0.0, 0.55])
def test_check_draft_supplements_related_posts_and_tags(ctx, app, min_score):
    ctx = replace(ctx, min_score=min_score)
    state, _ = run(ctx, "끝", "끝", {"improved_title": "새 제목", "message": "점검했습니다."},
                   mode="check", draft={"body": SAMPLE_POSTS[0]["body"]})
    assert state["tools_used"] == ["detect_duplicate", "suggest_tags", "get_post"]
    messages = [message for message in state["messages"] if isinstance(message, ToolMessage)]
    candidates = tool_result(messages[0])["result"]["candidates"]
    expected_ids = [hit["post_id"] for hit in candidates if hit["score"] >= min_score][:2]
    assert len(expected_ids) == (2 if min_score == 0 else 1)
    assert [step["args"]["post_id"] for step in state["steps"] if step["tool"] == "get_post"] == expected_ids
    assert all(step["source"] == "rules" and step["ok"] for step in state["steps"])
    assert state["failures"] == []
    entries = read_jsonl(app.config["AGENT_LOG_PATH"])
    assert [entry["supplemented_tools"] for entry in entries
            if entry["node"] == "select_tool" and entry["source"] == "rules"] == [
        ["detect_duplicate"], ["suggest_tags", *(["get_post"] * len(expected_ids))],
    ]


def test_check_draft_prioritizes_tags_when_one_step_remains(ctx):
    state, _ = run(ctx, "끝", {"improved_title": "새 제목", "message": "점검했습니다."},
                   mode="check", draft={"body": SAMPLE_POSTS[0]["body"]}, max_steps=2)

    assert state["tools_used"] == ["detect_duplicate", "suggest_tags"]
    assert state["step_count"] == len(state["steps"]) == 2
    assert all(step["source"] == "rules" for step in state["steps"])
    assert state["failures"] == []


@pytest.mark.parametrize(("max_steps", "source"), [(2, "rules"), (5, "llm")])
def test_check_draft_keeps_both_required_tools_in_overlong_selection(ctx, max_steps, source):
    body = SAMPLE_POSTS[0]["body"]
    state, _ = run(ctx, tool_calls(
        ("search", "search_posts", {"keyword": "프로세스"}),
        ("duplicate", "detect_duplicate", {"body": body}),
        ("duplicate-again", "detect_duplicate", {"body": "다른 본문"}),
        ("tags", "suggest_tags", {"body": body}),
    ), mode="check", draft={"body": body}, max_steps=max_steps)

    assert [(step["tool"], step["source"]) for step in state["steps"][:2]] == [
        ("detect_duplicate", source), ("suggest_tags", source),
    ]
    assert [step["tool"] for step in state["steps"][2:]] == (["get_post"] if max_steps == 5 else [])


def test_rag_ask_returns_answer_question_json(ctx):
    question = SAMPLE_POSTS[0]["body"]
    state, model = run(ctx, tool_calls(("ask", "rag_ask", {"question": question})), "끝", intent="rag_qa")
    expected = answer_question(question, ctx.index_path, ctx.embed, ctx.generate, min_score=ctx.min_score)
    message = model.calls[2]["input"][-1]
    assert state["tools_used"] == ["rag_ask"]
    assert tool_result(message) == {"ok": True, "result": expected}
    assert message.tool_call_id == "ask"


def test_check_draft_supplements_required_candidate_after_model_tools(ctx):
    body = SAMPLE_POSTS[0]["body"]
    state, model = run(ctx, tool_calls(
        ("duplicate", "detect_duplicate", {"body": body}),
        ("unrelated", "get_post", {"post_id": 2}),
        ("tags", "suggest_tags", {"body": body}),
    ), "끝", mode="check", draft={"body": body})
    step = state["steps"][-1]
    assert (step["tool"], step["args"], step["source"], step["ok"]) == (
        "get_post", {"post_id": 1}, "rules", True,
    )
    assert "get_post로 조회가 필요한 관련 글 번호: [1]" in model.calls[1]["input"][0].content


def test_recursion_error_returns_last_state(ctx, app, monkeypatch):
    ainvoke = CompiledStateGraph.ainvoke

    async def low_limit(graph, state, config, **kwargs):
        assert config["recursion_limit"] == 4 * 6 + 10
        return await ainvoke(graph, state, {**config, "recursion_limit": 4}, **kwargs)

    monkeypatch.setattr(CompiledStateGraph, "ainvoke", low_limit)
    state, _ = run(ctx, tool_calls(("get", "get_post", {"post_id": 1})))
    assert state["intent"] == "thread_summary"
    assert state["step_count"] == 1
    assert state["tools_used"] == ["get_post"]
    assert state["failures"] == ["그래프 반복 상한 초과"]
    entry = read_jsonl(app.config["AGENT_LOG_PATH"])[-1]
    assert (entry["run_id"], entry["kind"], entry["failures"]) == (state["run_id"], "final", state["failures"])


def test_agent_log_has_one_line_per_node_and_final(ctx, app):
    request = "요청" * 250
    draft = {"body": "문" * 5000}
    state, _ = run(ctx, "끝", intent="writing_help", request=request, draft=draft)
    entries = read_jsonl(app.config["AGENT_LOG_PATH"])
    assert [entry["node"] for entry in entries[:-1]] == [
        "classify", "select_tool", "run_tools", "check_result", "select_tool", "compose",
    ]
    assert [entry["kind"] for entry in entries].count("final") == 1
    assert all(entry["run_id"] == state["run_id"] and entry["ts"] for entry in entries)
    requests = [entry["request"] for entry in entries if "request" in entry]
    args = [entry["args"] for entry in entries if "args" in entry]
    assert requests and all(value == request[:200] for value in requests)
    assert args and all(len(value) <= 200 for value in args)
    assert len(read_jsonl(ctx.tool_log_path)[0]["args"]) == 200
    final = entries[-1]
    assert final["kind"] == "final"
    assert {key: final[key] for key in ("intent", "route_source", "tools_used", "failures", "step_count")} == {
        key: state[key] for key in ("intent", "route_source", "tools_used", "failures", "step_count")
    }


def test_selection_keeps_llm_message_metadata(ctx):
    selection = AIMessage(
        content="", id="llm-msg-1", additional_kwargs={"thought_signature": "sig"},
        response_metadata={"model_name": "fake"},
        tool_calls=[
            {"id": "ok", "name": "get_post", "args": {"post_id": 1}},
            {"id": "huge", "name": "get_post", "args": {"post_id": 2**64}},
        ],
    )
    state, _ = run(ctx, selection, "끝", "끝", intent="rag_qa", request="프로세스 글 찾아줘")

    kept = next(m for m in state["messages"] if isinstance(m, AIMessage) and m.id == "llm-msg-1")
    assert kept.additional_kwargs == {"thought_signature": "sig"}
    assert kept.response_metadata["model_name"] == "fake"
    assert [call["id"] for call in kept.tool_calls] == ["ok"]


@pytest.mark.parametrize(("unsafe_field", "value"), [
    ("usage_metadata", {"input_tokens": 2**64, "output_tokens": 1, "total_tokens": 2**64}),
    ("additional_kwargs", {"bad": object()}),
])
def test_selection_preserves_serializable_fields_and_thought_signature(ctx, monkeypatch, unsafe_field, value):
    saver = InMemorySaver()
    monkeypatch.setattr(graph_module, "InMemorySaver", lambda: saver)
    kwargs = {"__gemini_function_call_thought_signatures__": {"ok": "c2ln"}, "safe": "value"}
    usage = {"input_tokens": 2, "output_tokens": 1, "total_tokens": 3}
    fields = {"additional_kwargs": kwargs, "usage_metadata": usage}
    fields[unsafe_field] = {**fields[unsafe_field], **value}
    selection = AIMessage(
        content="선택", id="llm-with-signature", response_metadata={"model_name": "fake"},
        tool_calls=[{"id": "ok", "name": "get_post", "args": {"post_id": 1}}], **fields,
    )

    state, _ = run(ctx, selection, intent="rag_qa", request="프로세스 글 찾아줘")

    checkpoint = saver.get({"configurable": {"thread_id": state["run_id"]}})
    kept = next(
        message for message in checkpoint["channel_values"]["messages"]
        if isinstance(message, AIMessage) and message.tool_calls == selection.tool_calls
    )
    assert kept.additional_kwargs == kwargs
    assert kept.id == selection.id
    assert kept.content == selection.content
    assert kept.response_metadata == selection.response_metadata
    assert kept.usage_metadata == (None if unsafe_field == "usage_metadata" else usage)


@pytest.mark.parametrize("first_args", [
    pytest.param({"post_id": 2**64}, id="unsafe-args"),
    pytest.param({"post_id": 1}, id="step-budget"),
])
def test_selection_drops_positional_signatures_when_first_call_is_filtered(ctx, first_args):
    signatures = {"__gemini_function_call_thought_signatures__": {"required": "c2ln"}}
    text = {"type": "text", "text": "선택"}
    selection = AIMessage(
        content=[{"type": "function_call_signature", "index": 0, "signature": "b2xk"}, text],
        additional_kwargs=signatures,
        tool_calls=[
            {"id": "first", "name": "get_post", "args": first_args},
            {"id": "required", "name": "rag_ask", "args": {"question": "프로세스 글 찾아줘"}},
        ],
    )

    state, _ = run(ctx, selection, intent="rag_qa", request="프로세스 글 찾아줘", max_steps=2)

    kept = next(m for m in state["messages"] if isinstance(m, AIMessage) and m.tool_calls)
    assert [call["id"] for call in kept.tool_calls] == ["required"]
    assert kept.content == [text]
    assert kept.additional_kwargs == signatures


@pytest.mark.parametrize("extra", [
    {"content": [{"type": "text", "text": "x", "n": 2**64}]},
    {"content": "", "additional_kwargs": {"n": 2**64}},
    {"content": "", "response_metadata": {"n": 2**64}},
    {"content": "", "usage_metadata": {"input_tokens": 2**64, "output_tokens": 1, "total_tokens": 2**64}},
])
def test_selection_with_huge_int_outside_tool_args_does_not_crash(ctx, extra):
    selection = AIMessage(**extra, tool_calls=[{"id": "ok", "name": "get_post", "args": {"post_id": 1}}])
    state, _ = run(ctx, selection, "끝", "끝", intent="rag_qa", request="프로세스 글 찾아줘")

    assert any(step["tool"] == "get_post" and step["args"] == {"post_id": 1} for step in state["steps"])
