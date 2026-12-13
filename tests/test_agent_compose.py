import asyncio
import json
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app import llm
from app.agent import chat_model, run
from app.agent.graph import run_graph
from app.mcp import registry
from app.mcp.registry import context_from_app
from app.rag.ask import answer_question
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


def search_calls(count):
    keywords = ["프로세스", "RAG", "TCP", "BFS", "회고"]
    return [(f"search-{i}", "search_posts", {"keyword": keyword}) for i, keyword in enumerate(keywords[:count])]


def run_graph_script(ctx, *responses, intent=None, request="게시판 요청", draft=None, mode=None, post_id=None):
    decisions = [] if mode == "check" else [{"intent": intent}]
    model = FakeToolModel(messages=iter([*decisions, *responses]))
    return asyncio.run(run_graph(request, draft, mode, post_id, ctx, model)), model


def test_check_draft_reserves_retries_and_details_when_model_fills_budget(ctx):
    draft = {"body": SAMPLE_POSTS[0]["body"]}
    state, _ = run_graph_script(ctx, tool_calls(
        ("bad-dup", "detect_duplicate", {"title": "x"}),
        ("bad-tags", "suggest_tags", {"title": "x"}),
        *search_calls(4),
    ), "끝", {"improved_title": "새 제목", "message": "점검했습니다."}, mode="check", draft=draft)

    assert state["step_count"] <= 6
    assert state["result"]["duplicate"] is not None
    assert state["result"]["suggested_tags"]
    assert "get_post" in state["tools_used"]
    assert state["result"]["related_posts"][0]["comment_count"] == 1
    assert [(step["tool"], step["source"], step["ok"]) for step in state["steps"]
            if step["tool"] in ("detect_duplicate", "suggest_tags")] == [
        ("detect_duplicate", "llm", False), ("suggest_tags", "llm", False),
        ("detect_duplicate", "rules", True), ("suggest_tags", "rules", True),
    ]


def test_writing_help_reserves_retry_when_model_fills_budget(ctx):
    draft = {"body": SAMPLE_POSTS[1]["body"]}
    state, _ = run_graph_script(ctx, tool_calls(
        ("bad-tags", "suggest_tags", {"title": "x"}), *search_calls(5),
    ), "끝", {"improved_title": "새 제목", "message": "점검했습니다."}, intent="writing_help", draft=draft)

    assert state["step_count"] <= 6
    assert "RAG" in state["result"]["suggested_tags"]
    assert [(step["source"], step["ok"]) for step in state["steps"] if step["tool"] == "suggest_tags"] == [
        ("llm", False), ("rules", True),
    ]


def test_thread_summary_reserves_retries_when_model_fills_budget(ctx):
    state, _ = run_graph_script(ctx, tool_calls(
        ("wrong-get", "get_post", {"post_id": 2}),
        ("wrong-sum", "summarize_thread", {"post_id": 2}),
        *search_calls(4),
    ), intent="thread_summary", post_id=1)

    assert state["step_count"] <= 6
    assert state["result"] == {"post": SAMPLE_POSTS[0], "summary": "가짜 답변"}
    assert [(step["tool"], step["source"], step["ok"]) for step in state["steps"]
            if step["tool"] in ("get_post", "summarize_thread")] == [
        ("get_post", "llm", False), ("summarize_thread", "llm", False),
        ("get_post", "rules", True), ("summarize_thread", "rules", True),
    ]


def last_line(answer):
    return answer.splitlines()[-1]


def test_rag_qa_result_is_the_rag_ask_result(ctx):
    question = SAMPLE_POSTS[0]["body"]
    state, _ = run_graph_script(
        ctx, tool_calls(("ask", "rag_ask", {"question": question})), "끝", intent="rag_qa", request=question,
    )
    expected = answer_question(question, ctx.index_path, ctx.embed, ctx.generate, min_score=ctx.min_score)
    assert state["result"] == {key: expected[key] for key in ("answer", "sources", "insufficient")}
    assert state["answer"].startswith(expected["answer"])
    assert last_line(state["answer"]) == "사용한 tool: rag_ask"
    assert "실패한 단계" not in state["answer"]


def test_rag_qa_failure_falls_back_to_search_candidates(ctx, tmp_path):
    ctx = replace(ctx, index_path=tmp_path / "missing")
    state, _ = run_graph_script(
        ctx, tool_calls(("ask", "rag_ask", {"question": "프로세스"})), "끝",
        intent="rag_qa", request="프로세스 스레드 글 찾아줘",
    )
    assert [post["id"] for post in state["result"]["candidates"]] == [1]
    assert state["tools_used"] == ["search_posts"]
    assert state["failures"][0].startswith("rag_ask:")
    assert last_line(state["answer"]).startswith("실패한 단계: rag_ask:")
    assert "사용한 tool: search_posts" in state["answer"]
    assert SAMPLE_POSTS[0]["title"] in state["answer"]


def test_duplicate_check_recommends_comment_on_the_same_post(ctx):
    ctx = replace(ctx, dup_high=0.5)
    post = SAMPLE_POSTS[0]
    state, _ = run_graph_script(
        ctx,
        tool_calls(("dup", "detect_duplicate", {"title": post["title"], "body": post["body"]})),
        "끝", {"improved_title": "무시", "message": "이미 같은 글이 있습니다."},
        intent="duplicate_check",
    )
    result = state["result"]
    assert set(result) == {"duplicate", "related_posts", "recommendation", "target_post_id"}
    assert result["duplicate"]["level"] == "high"
    assert (result["recommendation"], result["target_post_id"]) == ("comment", 1)
    top = result["related_posts"][0]
    assert (top["post_id"], top["title"]) == (1, post["title"])
    assert top["score"] >= ctx.min_score
    assert state["answer"].startswith("이미 같은 글이 있습니다.")
    assert last_line(state["answer"]) == "사용한 tool: detect_duplicate"


def test_duplicate_check_new_topic_recommends_new_post(ctx):
    state, _ = run_graph_script(
        ctx, tool_calls(("dup", "detect_duplicate", {"body": "점심 메뉴를 고민한다"})), "끝",
        {"improved_title": "무시", "message": "새 글로 올려도 됩니다."}, intent="duplicate_check",
    )
    result = state["result"]
    assert (result["recommendation"], result["target_post_id"]) == ("new_post", None)
    assert result["related_posts"] == []


def test_failed_duplicate_check_has_no_recommendation(ctx, tmp_path):
    ctx = replace(ctx, index_path=tmp_path / "missing")
    draft = {"body": SAMPLE_POSTS[0]["body"]}
    state, _ = run_graph_script(
        ctx, tool_calls(("dup", "detect_duplicate", draft)), "끝", "끝",
        mode="check", draft=draft,
    )

    assert state["result"]["duplicate"] is None
    assert state["result"]["recommendation"] is None
    assert state["result"]["target_post_id"] is None
    attempts = [step for step in state["steps"] if step["tool"] == "detect_duplicate"]
    assert [(step["ok"], step["source"]) for step in attempts] == [(False, "llm"), (False, "rules")]
    assert any(step["tool"] == "suggest_tags" for step in state["steps"])


def test_check_draft_retries_invalid_duplicate_check_with_rules(ctx):
    draft = {"body": SAMPLE_POSTS[0]["body"]}
    state, _ = run_graph_script(
        ctx, tool_calls(("bad-dup", "detect_duplicate", {"title": "x"})), "끝",
        {"improved_title": "새 제목", "message": "점검했습니다."}, mode="check", draft=draft,
    )

    assert state["result"]["duplicate"] is not None
    assert state["result"]["related_posts"][0]["comment_count"] == 1
    attempts = [step for step in state["steps"] if step["tool"] == "detect_duplicate"]
    assert [(step["source"], step["ok"]) for step in attempts] == [("llm", False), ("rules", True)]


def test_check_draft_omits_populated_candidates_below_min_score(ctx):
    draft = {"body": "점심 메뉴를 고민한다"}
    state, _ = run_graph_script(
        ctx, "끝", "끝", {"improved_title": "점심 메뉴 추천", "message": "새 글로 올려도 됩니다."},
        mode="check", draft=draft,
    )
    duplicate = next(message for message in state["messages"]
                     if isinstance(message, ToolMessage) and message.name == "detect_duplicate")
    candidates = json.loads(duplicate.content)["result"]["candidates"]
    assert candidates and all(hit["score"] < ctx.min_score for hit in candidates)
    assert state["result"]["related_posts"] == []
    assert state["result"]["recommendation"] == "new_post"
    assert state["tools_used"] == ["detect_duplicate", "suggest_tags"]
    assert [step["tool"] for step in state["steps"]] == state["tools_used"]


def test_check_draft_result_has_every_field(ctx):
    ctx = replace(ctx, dup_high=0.5)
    draft = {"title": SAMPLE_POSTS[0]["title"], "body": SAMPLE_POSTS[0]["body"]}
    state, _ = run_graph_script(
        ctx, "끝", "끝", {"improved_title": "더 좋은 제목", "message": "점검했습니다."}, mode="check", draft=draft,
    )
    result = state["result"]
    assert set(result) == {
        "duplicate", "related_posts", "recommendation", "target_post_id", "improved_title", "suggested_tags",
    }
    assert (result["recommendation"], result["target_post_id"]) == ("comment", 1)
    assert result["improved_title"] == "더 좋은 제목"
    assert "운영체제" in result["suggested_tags"]
    top = result["related_posts"][0]
    assert (top["post_id"], top["comment_count"]) == (1, 1)
    assert state["tools_used"] == ["detect_duplicate", "suggest_tags", "get_post"]
    assert "사용한 tool: detect_duplicate, suggest_tags, get_post" in state["answer"].splitlines()


def test_writing_help_result(ctx):
    draft = {"title": SAMPLE_POSTS[1]["title"], "body": SAMPLE_POSTS[1]["body"]}
    state, _ = run_graph_script(
        ctx, "끝", "끝", {"improved_title": "새 제목", "message": "제목을 다듬었어요."},
        intent="writing_help", draft=draft,
    )
    assert set(state["result"]) == {"improved_title", "suggested_tags"}
    assert state["result"]["improved_title"] == "새 제목"
    assert "RAG" in state["result"]["suggested_tags"]


def test_writing_help_retries_invalid_tags_with_rules(ctx):
    draft = {"body": SAMPLE_POSTS[1]["body"]}
    state, _ = run_graph_script(
        ctx, tool_calls(("bad-tags", "suggest_tags", {"title": "x"})), "끝", "끝",
        {"improved_title": "새 제목", "message": "태그를 추천합니다."}, intent="writing_help", draft=draft,
    )

    assert "RAG" in state["result"]["suggested_tags"]
    assert [(step["tool"], step["source"], step["ok"]) for step in state["steps"]] == [
        ("suggest_tags", "llm", False), ("suggest_tags", "rules", True),
    ]


def test_thread_summary_with_post_id(ctx):
    state, _ = run_graph_script(
        ctx,
        tool_calls(("get", "get_post", {"post_id": 1}), ("sum", "summarize_thread", {"post_id": 1})),
        "끝", intent="thread_summary", post_id=1,
    )
    assert state["result"] == {"post": SAMPLE_POSTS[0], "summary": "가짜 답변"}
    assert state["answer"].startswith("가짜 답변")
    assert last_line(state["answer"]) == "사용한 tool: get_post, summarize_thread"


def test_thread_summary_rejects_wrong_args_and_recovers_with_rules(ctx):
    state, _ = run_graph_script(
        ctx, tool_calls(("wrong-get", "get_post", {"post_id": 2}),
                        ("wrong-sum", "summarize_thread", {"post_id": 2})),
        "끝", "끝", intent="thread_summary", post_id=1,
    )
    assert [(step["tool"], step["args"]["post_id"], step["ok"], step["source"]) for step in state["steps"]] == [
        ("get_post", 2, False, "llm"), ("summarize_thread", 2, False, "llm"),
        ("get_post", 1, True, "rules"), ("summarize_thread", 1, True, "rules"),
    ]
    assert state["tools_used"] == ["get_post", "summarize_thread"]
    assert state["result"] == {"post": SAMPLE_POSTS[0], "summary": "가짜 답변"}
    assert len(state["failures"]) == 2
    for failure in state["failures"]:
        assert "대상 글 번호 1" in failure
        assert "2" in failure
        assert failure in last_line(state["answer"])


def test_thread_summary_rejects_result_with_wrong_id(ctx, monkeypatch):
    spec = registry._TOOLS["summarize_thread"]
    monkeypatch.setitem(registry._TOOLS, "summarize_thread", replace(
        spec, handler=lambda *_: {"post_id": 2, "title": SAMPLE_POSTS[1]["title"], "summary": "WRONG SUMMARY"},
    ))
    state, _ = run_graph_script(
        ctx, tool_calls(("get", "get_post", {"post_id": 1}), ("sum", "summarize_thread", {"post_id": 1})),
        "끝", "끝", intent="thread_summary", post_id=1,
    )
    assert state["result"] == {"post": SAMPLE_POSTS[0], "summary": None}
    assert state["tools_used"] == ["get_post"]
    assert "WRONG SUMMARY" not in state["answer"]
    assert state["steps"][1]["ok"] is False
    assert "대상 글 번호 1" in state["steps"][1]["summary"]
    assert "2" in state["steps"][1]["summary"]
    retry = state["steps"][2]
    assert (retry["tool"], retry["ok"], retry["source"]) == ("summarize_thread", False, "rules")
    assert "대상 글 번호 1" in retry["summary"]
    assert len(state["steps"]) == 3


def test_thread_summary_without_post_id_lists_candidates(ctx):
    state, _ = run_graph_script(ctx, "끝", intent="thread_summary", request="프로세스 흐름 정리해줘")
    assert [post["id"] for post in state["result"]["candidates"]] == [1]
    assert "게시글 번호가 필요합니다" in state["failures"]
    assert "게시글 번호가 필요합니다" in state["answer"]
    assert SAMPLE_POSTS[0]["title"] in state["answer"]
    assert last_line(state["answer"]).startswith("실패한 단계: ")


@pytest.mark.parametrize("broken", [
    RuntimeError("가짜 모델 오류"),
    "깨진 값",
    {"improved_title": 5, "message": "x"},
    {"improved_title": "  ", "message": "x"},
    {"message": "제목 없음"},
])
@pytest.mark.parametrize("draft, expected_title", [
    ({"title": "초안 제목", "body": "본문 첫 줄\n둘째 줄"}, "초안 제목"),
    ({"body": "가" * 60 + "\n둘째 줄"}, "가" * 40),
])
def test_compose_llm_failure_uses_fallback_title(ctx, broken, draft, expected_title):
    state, _ = run_graph_script(ctx, "끝", "끝", broken, intent="writing_help", draft=draft)
    assert state["result"]["improved_title"] == expected_title
    assert state["failures"][-1].startswith("답변 작성 LLM 실패: ")
    assert last_line(state["answer"]) == f"실패한 단계: {'; '.join(state['failures'])}"
    assert "사용한 tool: suggest_tags" in state["answer"]


def test_result_post_ids_come_only_from_tool_results(ctx):
    ctx = replace(ctx, dup_high=0.5)
    post = SAMPLE_POSTS[0]
    state, _ = run_graph_script(
        ctx,
        tool_calls(("dup", "detect_duplicate", {"body": post["body"]})),
        "끝", {"improved_title": "#99 글", "message": "#99 글에 댓글을 남기세요."},
        intent="duplicate_check",
    )
    result = state["result"]
    assert result["target_post_id"] == 1
    assert 99 not in [hit["post_id"] for hit in result["related_posts"]]
    assert "99" not in json.dumps(result)


def test_run_request_returns_the_documented_keys(ctx):
    model = FakeToolModel(messages=iter([
        {"intent": "thread_summary"}, tool_calls(("get", "get_post", {"post_id": 1})), "끝",
    ]))
    result = run.run_request("요약해줘", None, None, 1, ctx, model=model)
    assert set(result) == {
        "run_id", "intent", "route_source", "answer", "tools_used", "failures", "steps", "result",
    }
    assert (result["intent"], result["route_source"]) == ("thread_summary", "llm")
    assert result["tools_used"] == ["get_post", "summarize_thread"]


def test_run_request_without_a_model_finishes_with_rules(ctx, monkeypatch):
    def no_key():
        raise llm.LLMError("GEMINI_API_KEY가 설정되지 않았습니다")

    monkeypatch.setattr(chat_model, "make_chat_model", no_key)
    result = run.run_request("프로세스와 스레드 차이를 설명한 글을 찾아줘", None, None, None, ctx)
    assert (result["intent"], result["route_source"]) == ("rag_qa", "rules")
    assert result["tools_used"] == ["rag_ask"]
    assert any(item.startswith("요청 분류 LLM 실패") for item in result["failures"])
    assert any(item.startswith("tool 선택 LLM 실패") for item in result["failures"])
    assert last_line(result["answer"]).startswith("실패한 단계: ")

    draft = {"body": SAMPLE_POSTS[0]["body"]}
    result = run.run_request("점검해줘", draft, "check", None, ctx)
    assert result["intent"] == "check_draft"
    assert result["tools_used"] == ["detect_duplicate", "suggest_tags", "get_post"]
    assert result["result"]["improved_title"] == SAMPLE_POSTS[0]["body"][:40]
    assert any(item.startswith("답변 작성 LLM 실패") for item in result["failures"])
