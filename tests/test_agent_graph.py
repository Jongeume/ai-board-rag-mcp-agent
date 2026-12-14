import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph.state import CompiledStateGraph

from app import llm
from app.agent import graph
from app.agent.graph import build_graph, run_graph
from app.agent.slots import empty_slots
from app.mcp import registry
from app.mcp.registry import context_from_app
from scripts import agent_graph
from tests.fakes import (
    FakeToolModel, SAMPLE_POSTS, drop_index, fake_embed, fake_generate_factory, make_index, seed_sample_posts,
)


@pytest.fixture
def ctx(app):
    ctx = replace(context_from_app(app), embed=fake_embed, generate=fake_generate_factory("가짜 답변"))
    seed_sample_posts(ctx.database_url)
    make_index(SAMPLE_POSTS, ctx.database_url)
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


def test_graph_shape_and_mermaid(capsys, tmp_path):
    ctx = registry.ToolContext(
        database_url="unused",
        tool_log_path=tmp_path / "tool_calls.jsonl",
        embed=fake_embed,
        generate=fake_generate_factory("가짜 답변"),
    )
    diagram = build_graph([], None, ctx).get_graph()
    assert set(diagram.nodes) == {
        "__start__", "classify", "select_tool", "run_tools", "check_result", "fallback", "compose", "__end__",
    }
    assert {(edge.source, edge.target, edge.conditional) for edge in diagram.edges} == {
        ("__start__", "classify", False),
        ("classify", "select_tool", False),
        ("select_tool", "run_tools", True),
        ("select_tool", "select_tool", True),
        ("select_tool", "check_result", True),
        ("select_tool", "fallback", True),
        ("select_tool", "compose", True),
        ("run_tools", "check_result", False),
        ("check_result", "select_tool", True),
        ("check_result", "compose", True),
        ("fallback", "compose", False),
        ("compose", "__end__", False),
    }
    agent_graph.main()
    mermaid = capsys.readouterr().out.strip()
    assert mermaid == diagram.draw_mermaid().strip()
    assert {edge.data for edge in diagram.edges if edge.conditional} == {
        "tool 호출 있음", "인자 오류만", "다시 알림", "기본 tool", "끝", "빈 칸 있음", "완료 또는 상한",
    }


@pytest.mark.parametrize(("request_text", "draft", "mode", "post_id", "name", "args"), [
    ("프로세스 설명해줘", None, None, None, "rag_ask", {"question": "프로세스 설명해줘"}),
    ("댓글 요약해줘", None, None, 1, "get_post", {"post_id": 1}),
    ("점검해줘", {"title": "초안", "body": "프로세스"}, "check", None,
     "detect_duplicate", {"title": "초안", "body": "프로세스"}),
    ("프로세스 중복 확인", {"body": "  "}, None, None, "detect_duplicate", {"body": "프로세스 중복 확인"}),
    ("태그 추천해줘", {"body": "프로세스"}, None, None, "suggest_tags", {"body": "프로세스"}),
    ("프로세스 흐름 정리해줘", None, None, None, "search_posts", {"keyword": "프로세스"}),
], ids=["rag_qa", "thread_summary", "check_draft", "duplicate_check", "writing_help", "thread_summary_no_id"])
def test_fallback_runs_default_tool_when_model_is_missing(ctx, app, request_text, draft, mode, post_id, name, args):
    state = asyncio.run(run_graph(request_text, draft, mode, post_id, ctx, model=None))

    step, = state["steps"]
    assert (step["source"], step["tool"], step["args"], step["ok"]) == ("fallback", name, args, True)
    assert state["attempts"] == 1
    assert state["selection_failed"] is True
    assert state["tools_used"] == [name]
    assert state["answer"].splitlines()[0] == f"모델을 쓸 수 없어 기본 tool({name})로 대신했습니다."
    entry, = [entry for entry in read_jsonl(app.config["AGENT_LOG_PATH"]) if entry["node"] == "fallback"]
    assert (entry["run_id"], entry["tool"], entry["ok"]) == (state["run_id"], name, True)
    call_message, result_message = state["messages"][-2:]
    assert isinstance(call_message, AIMessage) and call_message.content == ""
    call, = call_message.tool_calls
    assert (call["name"], call["args"]) == (name, args)
    assert tool_result(result_message)["ok"] is True
    assert result_message.tool_call_id == call["id"]


def test_fallback_runs_once_after_two_model_errors(ctx):
    state, model = run(ctx, RuntimeError("첫 선택 오류"), RuntimeError("다시 선택 오류"), post_id=1)

    assert len(model.calls) == 3  # Router and two selection turns.
    assert model.calls[-1]["input"][-1].text.startswith("[빈 칸 알림]")
    step, = state["steps"]
    assert (step["tool"], step["source"]) == ("get_post", "fallback")
    assert state["iterations"] == 0


def test_no_fallback_when_model_ends_by_itself(ctx):
    state, _ = run(ctx, "끝", "끝", post_id=1)

    assert state["steps"] == []
    assert state["selection_failed"] is False


def test_no_fallback_at_iteration_limit(ctx, app):
    state, _ = run(
        ctx, tool_calls(("search-1", "search_posts", {"keyword": "프로세스"})),
        tool_calls(("search-2", "search_posts", {"keyword": "TCP"})), post_id=1, max_steps=2,
    )

    assert [step["source"] for step in state["steps"]] == ["llm", "llm"]
    assert "최대 반복(2회)에 도달해 멈췄습니다" in state["failures"]
    assert not any(entry["node"] == "fallback" for entry in read_jsonl(app.config["AGENT_LOG_PATH"]))


def test_no_fallback_after_any_tool_call(ctx):
    state, _ = run(
        ctx, tool_calls(("missing", "get_post", {"post_id": 999})),
        RuntimeError("첫 선택 오류"), RuntimeError("다시 선택 오류"),
        intent="rag_qa", request="프로세스 설명해줘",
    )

    step, = state["steps"]
    assert (step["source"], step["ok"]) == ("llm", False)
    assert state["attempts"] == 1
    assert "tool 선택 LLM 실패: 다시 선택 오류" in state["failures"]


def test_fallback_goes_through_input_validation(ctx, app):
    state = asyncio.run(run_graph("점검해줘", {"body": "가" * 5001}, "check", None, ctx, model=None))

    step, = state["steps"]
    assert (step["source"], step["tool"], step["ok"]) == ("fallback", "detect_duplicate", False)
    assert state["attempts"] == 1
    assert state["tools_used"] == []
    assert any("invalid_input" in reason and "body" in reason and "5000" in reason for reason in state["failures"])
    assert tool_result(state["messages"][-1])["error"]["code"] == "invalid_input"
    entry, = [entry for entry in read_jsonl(app.config["AGENT_LOG_PATH"]) if entry["node"] == "fallback"]
    assert (entry["tool"], entry["ok"]) == ("detect_duplicate", False)


def test_fallback_without_args_writes_log_line(tmp_path, monkeypatch):
    log_path = tmp_path / "agent_runs.jsonl"
    monkeypatch.setenv("AGENT_LOG_PATH", str(log_path))
    # A blank request normally routes to rag_qa, so force the thread_summary intent.
    monkeypatch.setattr(graph, "route", lambda *_: {"intent": "thread_summary", "route_source": "rules"})
    ctx = registry.ToolContext(
        database_url="unused",
        tool_log_path=tmp_path / "tool_calls.jsonl",
        embed=fake_embed,
        generate=fake_generate_factory("가짜 답변"),
    )
    asyncio.run(run_graph("   ", None, None, None, ctx, model=None))

    entry, = [entry for entry in read_jsonl(log_path) if entry["node"] == "fallback"]
    assert entry["ok"] is False
    assert entry["args"] is None
    assert entry["reason"] == "기본 tool 을 부를 인자가 없습니다"


def test_rag_qa_fallback_uses_search_posts_when_rag_ask_fails(ctx, app):
    drop_index(ctx.database_url)
    request = "TCP 찾아줘"
    state = asyncio.run(run_graph(request, None, None, None, ctx, model=None))

    assert [(step["tool"], step["ok"], step["source"]) for step in state["steps"]] == [
        ("rag_ask", False, "fallback"), ("search_posts", True, "fallback"),
    ]
    args = [{"question": request}, {"keyword": "TCP"}]
    assert [step["args"] for step in state["steps"]] == args
    assert state["tools_used"] == ["search_posts"]
    assert state["attempts"] == 2
    assert state["iterations"] == 0
    assert "답변 또는 후보: 확인하지 못함" not in state["failures"]
    assert state["answer"].splitlines()[0] == "모델을 쓸 수 없어 기본 tool(search_posts)로 대신했습니다."
    assert "사용한 tool: search_posts(fallback)" in state["answer"].splitlines()
    entries = [entry for entry in read_jsonl(app.config["AGENT_LOG_PATH"]) if entry["node"] == "fallback"]
    assert [(entry["tool"], json.loads(entry["args"]), entry["ok"]) for entry in entries] == [
        ("rag_ask", [args[0]], False), ("search_posts", [args[1]], True),
    ]
    first_call, first_result, next_call, next_result = state["messages"][-4:]
    for call_message, result_message, step in zip(
        (first_call, next_call), (first_result, next_result), state["steps"], strict=True,
    ):
        assert isinstance(call_message, AIMessage) and call_message.content == ""
        call, = call_message.tool_calls
        assert (call["name"], call["args"]) == (step["tool"], step["args"])
        assert tool_result(result_message)["ok"] is step["ok"]
        assert result_message.tool_call_id == call["id"]


def test_rag_qa_fallback_skips_search_with_empty_keyword(ctx):
    drop_index(ctx.database_url)
    state = asyncio.run(run_graph("   ", None, None, None, ctx, model=None))

    assert [step["tool"] for step in state["steps"]] == ["rag_ask"]
    assert "search_posts: 검색어가 비어 있어 부르지 않았습니다" in state["failures"]


def test_rag_qa_fallback_stops_after_rag_ask_success(ctx):
    state = asyncio.run(run_graph("TCP 찾아줘", None, None, None, ctx, model=None))

    step, = state["steps"]
    assert (step["tool"], step["ok"], step["source"]) == ("rag_ask", True, "fallback")


@pytest.mark.parametrize("selection", [
    AIMessage(content="", invalid_tool_calls=[
        {"id": "bad", "name": "get_post", "args": "{", "error": "JSON 오류"},
    ]),
    tool_calls(("bad", "get_post", {"post_id": object()})),
], ids=["invalid_tool_calls", "non_json_args"])
def test_no_fallback_after_invalid_only_selection(ctx, selection):
    state, model = run(ctx, selection, RuntimeError("선택 오류"), RuntimeError("다시 선택 오류"), post_id=1)

    assert len(model.calls) == 4
    assert state["selection_failed"] is True
    assert not state["steps"]
    assert state["attempts"] == 1


def test_fallback_after_self_end_then_reminder_error(ctx):
    state, model = run(ctx, "끝", RuntimeError("다시 선택 오류"), post_id=1)

    assert model.calls[-1]["input"][-1].text.startswith("[빈 칸 알림]")
    step, = state["steps"]
    assert (step["tool"], step["source"]) == ("get_post", "fallback")


def test_no_fallback_when_iteration_limit_is_zero(ctx, app):
    state = asyncio.run(run_graph("TCP 찾아줘", None, None, None, ctx, model=None, max_steps=0))

    assert not state["steps"]
    assert "최대 반복(0회)에 도달해 멈췄습니다" in state["failures"]
    assert not any(entry["node"] == "fallback" for entry in read_jsonl(app.config["AGENT_LOG_PATH"]))


def test_fallback_log_records_args(ctx, app):
    draft = {"body": "프로세스 문맥 교환", "title": "제목" * 100}
    asyncio.run(run_graph("태그 추천해줘", draft, None, None, ctx, model=None))

    entry, = [entry for entry in read_jsonl(app.config["AGENT_LOG_PATH"]) if entry["node"] == "fallback"]
    assert draft["body"] in entry["args"]
    assert entry["args"] == json.dumps([draft], ensure_ascii=False)[:200]


def test_fallback_reports_failure_honestly(ctx):
    drop_index(ctx.database_url)
    state = asyncio.run(run_graph("점검해줘", {"body": "프로세스"}, "check", None, ctx, model=None))

    failure, = [reason for reason in state["failures"] if reason.startswith("detect_duplicate:")]
    assert failure in state["answer"].splitlines()[-1]
    assert state["answer"].splitlines()[0] == "모델을 쓸 수 없어 기본 tool(detect_duplicate)을 시도했지만 실패했습니다."


@pytest.mark.parametrize(("request_text", "keyword"), [("  글?  ", "글?"), ("   ", None)])
def test_fallback_search_when_no_keyword_is_extracted(ctx, request_text, keyword):
    state, _ = run(ctx, RuntimeError("선택 오류"), RuntimeError("선택 오류"), request=request_text)

    if keyword is None:
        assert not state["steps"]
        assert "기본 tool 을 부를 인자가 없습니다" in state["failures"]
    else:
        step, = state["steps"]
        assert (step["tool"], step["args"]) == ("search_posts", {"keyword": keyword})


def test_get_post_runs_over_mcp(ctx):
    state, model = run(ctx, tool_calls(("get-1", "get_post", {"post_id": 1})), "끝", request="요약해줘")
    assert state["tools_used"] == ["get_post"]
    assert state["iterations"] == len(state["steps"]) == 1
    assert state["steps"][0]["result"] == SAMPLE_POSTS[0]
    entry, = read_jsonl(ctx.tool_log_path)
    assert (entry["caller"], entry["tool"], entry["ok"]) == ("agent", "get_post", True)
    message = model.calls[2]["input"][-2]
    assert tool_result(message) == {"ok": True, "result": SAMPLE_POSTS[0]}
    assert message.tool_call_id == "get-1"


def test_repeat_calls_are_blocked_and_count_toward_iteration_limit(ctx):
    responses = [tool_calls((f"get-{i}", "get_post", {"post_id": 1})) for i in range(8)]
    state, model = run(ctx, *responses, request="TCP 댓글 흐름 정리해줘")
    assert len(model.calls) == 9  # Router and eight selection turns.
    assert state["iterations"] == 8
    assert state["attempts"] == 8
    assert [step["n"] for step in state["steps"]] == list(range(1, 9))
    assert [step["ok"] for step in state["steps"]] == [True] + [False] * 7
    assert state["tools_used"] == ["get_post"]
    assert "최대 반복(8회)에 도달해 멈췄습니다" in state["failures"]
    assert "후보 글: 확인하지 못함" in state["failures"]
    assert [entry["tool"] for entry in read_jsonl(ctx.tool_log_path)] == ["get_post"]
    assert tool_result(state["messages"][-1]) == {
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
        ("search", "search_posts", {"keyword": "TCP"}),
    ), intent="rag_qa")
    assert state["tools_used"] == ["get_post", "rag_ask", "search_posts"]
    assert state["iterations"] == 1
    assert len(state["steps"]) == 7
    assert state["attempts"] == 7
    assert state["failures"][0] == "get_post: tool 별 상한(3회) 차단: get_post"
    assert [entry["tool"] for entry in read_jsonl(ctx.tool_log_path)] == [
        "get_post", "get_post", "get_post", "search_posts",
    ]
    assert [message.tool_call_id for message in state["messages"] if isinstance(message, ToolMessage)] == [
        "get-1", "ask", "get-2", "get-3", "get-4", "missing", "search",
    ]


def test_rag_qa_has_no_code_search_fallback(ctx):
    drop_index(ctx.database_url)
    state, _ = run(ctx, tool_calls(("ask", "rag_ask", {"question": "TCP 찾아줘"})), "끝",
                   intent="rag_qa", request="TCP 찾아줘")
    assert [step["tool"] for step in state["steps"]] == ["rag_ask"]
    assert state["tools_used"] == []
    assert "답변 또는 후보: 확인하지 못함" in state["failures"]


def test_rag_qa_blocked_rag_ask_still_allows_search_posts(ctx):
    drop_index(ctx.database_url)
    question = {"question": "TCP 찾아줘"}
    state, _ = run(
        ctx, tool_calls(("ask", "rag_ask", question)), tool_calls(("again", "rag_ask", question)),
        tool_calls(("search", "search_posts", {"keyword": "TCP"})), "끝",
        intent="rag_qa", request=question["question"],
    )

    assert "search_posts" in state["tools_used"]
    assert "answer" not in state["unfillable"]
    assert "답변 또는 후보: 확인하지 못함" not in state["failures"]
    blocked = next(message for message in state["messages"]
                   if isinstance(message, ToolMessage) and message.tool_call_id == "again")
    assert tool_result(blocked)["error"] == {
        "code": "blocked",
        "message": "같은 호출 반복 차단: rag_ask (이 칸(답변 또는 후보)은 search_posts 로 채울 수 있음)",
    }


def test_repeated_same_failure_is_reported_once(ctx):
    responses = [tool_calls((f"missing-{i}", "get_post", {"post_id": 999})) for i in range(10)]
    state, _ = run(ctx, *responses, intent="rag_qa", max_steps=10)

    assert len(state["steps"]) == 10
    assert state["failures"].count("get_post: 게시글을 찾을 수 없습니다") == 1
    assert state["failures"].count("get_post: 같은 호출 반복 차단: get_post") == 1
    assert len(state["failures"]) == len(set(state["failures"]))


def test_failed_mcp_tool_result_is_passed_to_the_next_selection(ctx):
    state, model = run(
        ctx, tool_calls(("missing", "get_post", {"post_id": 999})), "끝",
        intent="thread_summary", request="요약해줘",
    )
    assert state["failures"][0] == "get_post: 게시글을 찾을 수 없습니다"
    assert state["tools_used"] == []
    message = model.calls[2]["input"][-2]
    assert tool_result(message) == {
        "ok": False, "error": {"code": "not_found", "message": "게시글을 찾을 수 없습니다"},
    }
    assert message.tool_call_id == "missing"
    assert message.status == "error"


@pytest.mark.parametrize("first_response", ["끝", RuntimeError("가짜 모델 오류")])
def test_model_ends_without_tools_is_reminded_once(ctx, first_response):
    state, model = run(ctx, first_response, first_response, {"improved_title": "제목", "message": "안내"},
                       intent="writing_help")
    notices = [m for m in state["messages"] if isinstance(m, HumanMessage) and m.text.startswith("[빈 칸 알림]")]
    assert len(notices) == 1
    next_input = model.calls[2]["input"]
    assert next_input[-1] == notices[0]
    if isinstance(first_response, RuntimeError):
        assert not any(isinstance(message, AIMessage) for message in next_input)
    else:
        assert isinstance(next_input[-2], AIMessage)
        assert next_input[-2].text == "끝"
    expected = "tool 선택 LLM 실패: 가짜 모델 오류" if isinstance(first_response, RuntimeError) else "없음"
    assert notices[0].text.splitlines()[-3:] == [
        f"최근 실패: {expected}", "남은 반복: 8회",
        "필요한 tool 을 호출하세요. 더 할 수 없으면 tool 호출 없이 끝내세요.",
    ]
    assert state["iterations"] == 0
    if isinstance(first_response, RuntimeError):
        assert [step["source"] for step in state["steps"]] == ["fallback"]
        assert not empty_slots(state, ctx.min_score)
    else:
        assert not state["steps"]
        assert empty_slots(state, ctx.min_score)[0]["key"] == "tags"
        assert "추천 태그: 확인하지 못함" in state["failures"]


@pytest.mark.parametrize(("intent", "name", "key", "label"), [
    ("writing_help", "suggest_tags", "tags", "추천 태그"),
    ("check_draft", "detect_duplicate", "duplicate", "중복 판단"),
])
def test_blocked_call_marks_slot_unfillable(ctx, monkeypatch, intent, name, key, label):
    attempts = []

    def failed_tool(inputs, _ctx):
        attempts.append(inputs.body)
        raise llm.LLMError("도구 실행 실패")

    spec = registry._TOOLS[name]
    monkeypatch.setitem(registry._TOOLS, name, replace(spec, handler=failed_tool))
    body = SAMPLE_POSTS[0]["body"]
    draft = {"body": body}
    calls = [("first", name, draft)]
    mode = None
    if intent == "check_draft":
        calls.append(("tags", "suggest_tags", draft))
        mode = "check"
    state, _ = run(ctx, tool_calls(*calls), tool_calls(("again", name, draft)),
                   {"improved_title": "제목", "message": "안내"}, intent=intent, mode=mode, draft=draft)

    assert attempts == [body]
    assert state["iterations"] == 2
    reason = f"같은 호출 반복 차단: {name} (이 칸({label})은 더 시도할 수 없음)"
    expected = {key: reason}
    if intent == "check_draft":
        expected["detail"] = reason
        assert "관련 글 상세: 확인하지 못함" in state["failures"]
    assert state["unfillable"] == expected
    assert tool_result(state["messages"][-1])["error"] == {"code": "blocked", "message": reason}
    assert f"{name}: {reason}" in state["failures"]
    assert all(step["result"] is None for step in state["steps"] if step["tool"] == name)


def test_iteration_limit_reports_missing_slot_even_without_tool_errors(ctx):
    state, _ = run(ctx, tool_calls(("get", "get_post", {"post_id": 1})), post_id=1, max_steps=1)
    assert state["iterations"] == 1
    assert state["tools_used"] == ["get_post"]
    assert state["failures"] == ["최대 반복(1회)에 도달해 멈췄습니다", "글 · 요약 (요약): 확인하지 못함"]


def test_iteration_limit_does_not_report_failure_when_all_slots_are_filled(ctx):
    state, _ = run(ctx, tool_calls(("tags", "suggest_tags", {"body": SAMPLE_POSTS[1]["body"]})),
                   {"improved_title": "새 제목", "message": "점검했습니다."},
                   intent="writing_help", max_steps=1)
    assert state["iterations"] == 1
    assert state["tools_used"] == ["suggest_tags"]
    assert state["failures"] == []


def test_tool_limit_marks_slot_unfillable(ctx):
    responses = [tool_calls((f"bad-{i}", "suggest_tags", {"title": f"bad-{i}"})) for i in range(3)]
    state, _ = run(ctx, *responses, {"improved_title": "제목", "message": "안내"}, intent="writing_help")

    assert state["iterations"] == 3
    assert state["call_counts"]["suggest_tags"] == 3
    reason = "tool 별 상한(3회)에 닿아 더 시도할 수 없음: suggest_tags"
    assert state["unfillable"] == {"tags": reason}
    assert state["failures"].count(reason) == 1
    assert "추천 태그: 확인하지 못함" in state["failures"]


@pytest.mark.parametrize("min_score", [0.0, 0.55])
def test_check_draft_notice_lists_related_details(ctx, min_score):
    ctx = replace(ctx, min_score=min_score)
    body = SAMPLE_POSTS[0]["body"] + " RAG"
    expected_ids = [1, 2] if min_score == 0 else [1]
    details = [(f"get-{i}", "get_post", {"post_id": i}) for i in expected_ids]
    state, model = run(ctx, tool_calls(
        ("dup", "detect_duplicate", {"body": body}), ("tags", "suggest_tags", {"body": body}),
    ), tool_calls(*details), {"improved_title": "새 제목", "message": "점검했습니다."}, mode="check",
        draft={"body": body})

    candidates = state["steps"][0]["result"]["candidates"]
    assert expected_ids == [hit["post_id"] for hit in candidates if hit["score"] >= min_score][:2]
    notice = model.calls[1]["input"][-1]
    assert [line for line in notice.text.splitlines() if line.startswith("- ")] == [
        f"- 관련 글 상세 #{i}: get_post(post_id={i}) 성공 필요" for i in expected_ids
    ]
    assert [step["args"]["post_id"] for step in state["steps"] if step["tool"] == "get_post"] == expected_ids
    assert all(step["source"] == "llm" and step["ok"] for step in state["steps"])
    assert not empty_slots(state, ctx.min_score)
    assert state["failures"] == []


def test_slot_with_all_tools_at_limit_is_not_requested_again(ctx):
    ctx = replace(ctx, min_score=0.55)
    body = SAMPLE_POSTS[0]["body"]
    lookups = [tool_calls((f"get-{i}", "get_post", {"post_id": i})) for i in (2, 3, 4)]
    state, _ = run(
        ctx, *lookups, tool_calls(
            ("dup", "detect_duplicate", {"body": body}), ("tags", "suggest_tags", {"body": body}),
        ), "끝", mode="check", draft={"body": body},
    )

    after_tags = next(i for i, message in enumerate(state["messages"])
                      if isinstance(message, ToolMessage) and message.tool_call_id == "tags")
    notices = [message.text for message in state["messages"][after_tags + 1:]
               if isinstance(message, HumanMessage) and message.text.startswith("[빈 칸 알림]")]
    assert not any(line.startswith("- 관련 글 상세") for notice in notices for line in notice.splitlines())
    assert any("tool 별 상한(3회)에 닿아 더 시도할 수 없음" in failure for failure in state["failures"])


def test_overlong_selection_runs_every_call(ctx):
    body = SAMPLE_POSTS[0]["body"]
    state, _ = run(ctx, tool_calls(
        ("search", "search_posts", {"keyword": "프로세스"}),
        ("dup", "detect_duplicate", {"body": body}),
        ("tags", "suggest_tags", {"body": body}),
        ("detail", "get_post", {"post_id": 1}),
    ), {"improved_title": "제목", "message": "안내"}, mode="check", draft={"body": body}, max_steps=1)

    assert state["iterations"] == 1
    assert [(step["tool"], step["source"], step["ok"]) for step in state["steps"]] == [
        (name, "llm", True) for name in ("search_posts", "detect_duplicate", "suggest_tags", "get_post")
    ]
    assert not state["failures"]


def test_recursion_error_returns_last_state(ctx, app, monkeypatch):
    astream = CompiledStateGraph.astream

    async def low_limit(graph, state, config, **kwargs):
        assert config["recursion_limit"] == 4 * 8 + 10
        assert kwargs["stream_mode"] == "values"
        async for value in astream(graph, state, {**config, "recursion_limit": 4}, **kwargs):
            yield value

    monkeypatch.setattr(CompiledStateGraph, "astream", low_limit)
    state, _ = run(ctx, tool_calls(("get", "get_post", {"post_id": 1})))
    assert state["intent"] == "thread_summary"
    assert state["iterations"] == 1
    assert state["tools_used"] == ["get_post"]
    assert state["failures"] == ["그래프 반복 상한 초과"]
    assert "실패한 단계: 그래프 반복 상한 초과" in state["answer"]
    entry = read_jsonl(app.config["AGENT_LOG_PATH"])[-1]
    assert (entry["run_id"], entry["kind"], entry["failures"]) == (state["run_id"], "final", state["failures"])


def test_agent_log_has_one_line_per_node_and_final(ctx, app):
    request = "요청" * 250
    draft = {"body": "문" * 5000}
    state, _ = run(ctx, tool_calls(("get", "get_post", {"post_id": 1, "extra": draft["body"]})),
                   "끝", "끝", {"improved_title": "제목", "message": "안내"},
                   intent="writing_help", request=request, draft=draft)
    entries = read_jsonl(app.config["AGENT_LOG_PATH"])
    assert [entry["node"] for entry in entries[:-1]] == [
        "classify", "select_tool", "run_tools", "check_result", "select_tool", "select_tool", "compose",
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
    keys = ("intent", "route_source", "tools_used", "failures", "iterations")
    assert {key: final[key] for key in keys} == {key: state[key] for key in keys}
    assert final["iterations"] == 1
    assert final["empty_slots"] == ["추천 태그"]


def test_selection_keeps_llm_message_metadata(ctx):
    selection = AIMessage(
        content="", id="llm-msg-1", additional_kwargs={"thought_signature": "sig"},
        response_metadata={"model_name": "fake"},
        tool_calls=[
            {"id": "ok", "name": "get_post", "args": {"post_id": 1}},
            {"id": "bad", "name": "get_post", "args": {"post_id": object()}},
        ],
    )
    state, _ = run(ctx, selection, "끝", "끝", intent="rag_qa", request="프로세스 글 찾아줘")

    kept = next(m for m in state["messages"] if isinstance(m, AIMessage) and m.id == "llm-msg-1")
    assert kept.additional_kwargs == {"thought_signature": "sig"}
    assert kept.response_metadata["model_name"] == "fake"
    assert [call["id"] for call in kept.tool_calls] == ["ok"]
    assert state["attempts"] == 2


def test_selection_keeps_thought_signature_and_metadata(ctx):
    selection = AIMessage(
        content=[{"type": "function_call_signature", "index": 0, "signature": "c2ln"}],
        id="llm-with-signature",
        additional_kwargs={"__gemini_function_call_thought_signatures__": {"ok": "c2ln"}, "large": 2**64},
        response_metadata={"model_name": "fake", "nested": [{"n": 2**64}]},
        tool_calls=[{"id": "ok", "name": "get_post", "args": {"post_id": 1}}],
    )
    _, model = run(ctx, selection, "끝", intent="rag_qa", request="프로세스 글 찾아줘")

    kept = next(m for m in model.calls[2]["input"] if isinstance(m, AIMessage) and m.id == selection.id)
    assert kept.tool_calls == selection.tool_calls
    assert kept.additional_kwargs == selection.additional_kwargs
    assert kept.content == selection.content
    assert kept.response_metadata == selection.response_metadata


@pytest.mark.parametrize("invalid", [False, True])
def test_selection_drops_positional_signatures_when_first_call_is_filtered(ctx, invalid):
    signatures = {"__gemini_function_call_thought_signatures__": {"ok": "c2ln"}}
    text = {"type": "text", "text": "선택"}
    selection = AIMessage(
        content=[{"type": "function_call_signature", "index": 0, "signature": "b2xk"}, text],
        additional_kwargs=signatures,
        invalid_tool_calls=[{"id": "bad", "name": "get_post", "args": "{", "error": "JSON 오류"}] if invalid else [],
        tool_calls=[
            *([] if invalid else [{"id": "bad", "name": "get_post", "args": {"post_id": object()}}]),
            {"id": "ok", "name": "rag_ask", "args": {"question": "프로세스 글 찾아줘"}},
        ],
    )

    state, _ = run(ctx, selection, intent="rag_qa", request="프로세스 글 찾아줘")

    kept = next(m for m in state["messages"] if isinstance(m, AIMessage) and m.tool_calls)
    assert [call["id"] for call in kept.tool_calls] == ["ok"]
    assert not kept.invalid_tool_calls
    assert kept.content == [text]
    assert kept.additional_kwargs == signatures


def test_tool_arg_depth_limit_is_exact():
    def nested(depth):
        extra = None
        for _ in range(depth - 1):
            extra = {"extra": extra}
        return {"post_id": 1, "extra": extra}

    limit = graph.MAX_TOOL_ARG_DEPTH
    response = tool_calls(
        ("a", "get_post", nested(limit)),
        ("b", "get_post", nested(limit + 1)),
    )

    calls, failures = graph._valid_calls(response)

    assert [call["id"] for call in calls] == ["a"]
    assert failures == ["tool 선택 LLM 실패 (get_post): 인자 중첩이 32단을 넘습니다"]


def test_tool_arg_depth_stops_on_cycles():
    args = {}
    args["extra"] = args

    assert graph._arg_depth(args, 32) == 33


@pytest.mark.parametrize("extra", [
    {"content": [{"type": "text", "text": "x", "n": 2**64}]},
    {"content": "", "additional_kwargs": {"n": 2**64}},
])
def test_selection_with_huge_int_outside_tool_args_does_not_crash(ctx, extra):
    selection = AIMessage(**extra, tool_calls=[{"id": "ok", "name": "get_post", "args": {"post_id": 1}}])
    state, _ = run(ctx, selection, "끝", "끝", intent="rag_qa", request="프로세스 글 찾아줘")

    assert any(step["tool"] == "get_post" and step["args"] == {"post_id": 1} for step in state["steps"])


def test_all_invalid_selection_counts_as_iteration(ctx):
    selection = AIMessage(content="", invalid_tool_calls=[
        {"id": "bad", "name": "search_posts", "args": "{", "error": "닫는 괄호 누락"},
    ])
    state, model = run(ctx, selection, "끝", "끝", intent="rag_qa")
    assert state["iterations"] == 1
    assert not state["steps"]
    notice = model.calls[2]["input"][-1]
    assert isinstance(notice, HumanMessage)
    assert "최근 실패: tool 선택 LLM 실패 (search_posts): 닫는 괄호 누락" in notice.text.splitlines()
    assert "남은 반복: 7회" in notice.text.splitlines()


def test_no_fallback_when_model_only_returns_invalid_arguments(ctx):
    selection = AIMessage(content="", invalid_tool_calls=[
        {"id": "bad", "name": "get_post", "args": "{", "error": "닫는 괄호 누락"},
    ])
    state, _ = run(ctx, selection, selection, post_id=1, max_steps=2)

    assert not state["steps"]
    assert state["selection_failed"] is False
    assert state["iterations"] == 2


def test_notice_follows_tool_messages(ctx):
    _, model = run(ctx, tool_calls(("first", "get_post", {"post_id": 1}),
                                   ("second", "get_post", {"post_id": 2})), "끝", "끝", intent="rag_qa")
    messages = model.calls[2]["input"]
    assert [m.tool_call_id for m in messages[-3:-1] if isinstance(m, ToolMessage)] == ["first", "second"]
    assert isinstance(messages[-1], HumanMessage)
    assert messages[-1].text.startswith("[빈 칸 알림]")
    assert "최근 실패: 없음" in messages[-1].text.splitlines()
    assert "채워야 할 출력 칸:\n- 답변 또는 후보 — rag_ask 또는 search_posts 성공 필요" in messages[0].text
