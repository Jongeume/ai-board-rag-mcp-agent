from itertools import chain, count
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from app import llm
from app.agent import chat_model, graph, run
from app.db import REPO_ROOT
from app.rag import embeddings
from tests.fakes import FakeToolModel, SAMPLE_POSTS, fake_embed, fake_generate_factory, make_index, seed_sample_posts

EXAMPLE = "프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다. 이 질문을 게시판에 올려도 될까요?"
RESULT_KEYS = {"run_id", "intent", "route_source", "answer", "tools_used", "failures", "steps", "result"}


@pytest.fixture
def board(app, monkeypatch):
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)
    monkeypatch.setattr(llm, "generate", fake_generate_factory("가짜 답변"))
    seed_sample_posts(app.config["DATABASE"])
    make_index(SAMPLE_POSTS, app.config["RAG_INDEX_PATH"])


def use_model(monkeypatch, model):
    monkeypatch.setattr(chat_model, "make_chat_model", lambda: model)


def tool_calls(*calls):
    return AIMessage(content="", tool_calls=[{"id": i, "name": n, "args": a} for i, n, a in calls])


def post(client, **body):
    return client.post("/api/agent/run", json=body)


def cyclic_dict():
    value = {}
    value["self"] = value
    return value


def deeply_nested_dict():
    value = {}
    for _ in range(300):
        value = {"nested": value}
    return value


def test_agent_run_returns_result_keys(client, board, monkeypatch):
    use_model(monkeypatch, FakeToolModel(messages=iter([{"intent": "rag_qa"}])))
    response = post(client, request="프로세스 스레드 문맥 교환 비용")
    assert response.status_code == 200
    assert set(response.get_json()) == RESULT_KEYS


def test_agent_run_rejects_bad_input(client, board):
    draft = {"title": "t", "body": "b"}
    bad = [
        {}, {"request": "   "}, {"request": 5}, {"request": "가" * 1001},
        {"request": "x", "draft": "text"}, {"request": "x", "draft": [1]},
        {"request": "x", "mode": "other"}, {"request": "x", "mode": 1},
        {"request": "x", "post_id": "1"}, {"request": "x", "post_id": 0},
        {"request": "x", "post_id": True}, {"request": "x", "post_id": 1.5},
        {"request": "x", "mode": "check"}, {"request": "x", "mode": "check", "draft": {"title": "t"}},
        {"request": "x", "mode": "check", "draft": {"body": "  "}},
        {"request": "x", "draft": {**draft, "tags": "a"}}, {"request": "x", "draft": {**draft, "title": 3}},
    ]
    for body in bad:
        response = post(client, **body)
        assert response.status_code == 400, body
        assert response.get_json()["error"], body


def test_agent_run_model_errors_still_200(client, board, monkeypatch):
    use_model(monkeypatch, FakeToolModel(messages=iter([RuntimeError("모델 실패")] * 20)))
    response = post(client, request=EXAMPLE, mode="check", draft={"body": EXAMPLE})
    assert response.status_code == 200
    assert response.get_json()["failures"]


@pytest.mark.parametrize(("error", "reason"), [
    (llm.LLMError("GEMINI_API_KEY가 설정되지 않았습니다"), "GEMINI_API_KEY가 설정되지 않았습니다"),
    (RuntimeError("채팅 클라이언트 초기화 실패\n서비스 설정 오류"), "채팅 클라이언트 초기화 실패 서비스 설정 오류"),
])
def test_agent_run_without_chat_model_still_200(client, board, monkeypatch, error, reason):
    attempts = []

    def broken():
        attempts.append(True)
        raise error

    monkeypatch.setattr(chat_model, "make_chat_model", broken)
    for request in ("프로세스 스레드 글 찾아줘", "제목과 태그를 추천해줘"):
        attempts.clear()
        response = post(client, request=request, draft={"title": "초안", "body": EXAMPLE})
        assert response.status_code == 200
        data = response.get_json()
        assert set(data) == RESULT_KEYS
        assert len(attempts) == 1
        assert data["route_source"] == "rules"
        stages = ["요청 분류 LLM 실패, 규칙으로 분류", "tool 선택 LLM 실패"]
        if data["intent"] == "writing_help":
            stages.append("답변 작성 LLM 실패")
            assert data["result"]["improved_title"] == "초안"
        footer = data["answer"].splitlines()[-1]
        assert footer.startswith("실패한 단계: ")
        for stage in stages:
            assert f"{stage}: {reason}" in footer
        if isinstance(error, RuntimeError):
            assert "GEMINI_API_KEY" not in footer


def test_agent_run_reports_invalid_tool_call_and_recovers(client, board, monkeypatch):
    invalid = AIMessage(content="", invalid_tool_calls=[
        {"id": "broken", "name": "summarize_thread", "args": "{", "error": "JSON 구문 오류\n닫는 괄호 누락"},
    ])
    use_model(monkeypatch, FakeToolModel(messages=iter([{"intent": "thread_summary"}, invalid, "끝"])))

    response = post(client, request="댓글 흐름을 정리해줘", post_id=1)
    assert response.status_code == 200
    data = response.get_json()
    assert data["result"] == {"post": SAMPLE_POSTS[0], "summary": "가짜 답변"}
    assert all(step["source"] == "rules" for step in data["steps"])
    failure, = data["failures"]
    assert "summarize_thread" in failure
    assert "JSON 구문 오류" in failure and "닫는 괄호 누락" in failure
    assert "JSON 구문 오류 닫는 괄호 누락" in data["answer"].splitlines()[-1]


@pytest.mark.parametrize("post_id", [-(2**63), 0, 2**63, 2**64])
def test_agent_run_rejects_ids_outside_positive_sqlite_range(client, monkeypatch, post_id):
    use_model(monkeypatch, FakeToolModel(messages=iter([])))
    monkeypatch.setattr(run, "run_request", lambda *args, **kwargs: {"unexpected": "reached agent"})
    response = post(client, request="#1 댓글을 요약해줘", post_id=post_id)
    assert response.status_code == 400
    assert response.get_json() == {"error": "post_id는 1부터 9223372036854775807까지의 정수여야 합니다"}


def test_agent_run_preserves_post_number_in_request_text(client, board, monkeypatch):
    use_model(monkeypatch, FakeToolModel(messages=iter([{"intent": "thread_summary", "post_id": 2}, "끝", "끝"])))

    response = post(client, request="#1 댓글 흐름을 정리해줘")

    assert response.status_code == 200
    data = response.get_json()
    assert data["result"] == {"post": SAMPLE_POSTS[0], "summary": "가짜 답변"}
    assert [step["args"] for step in data["steps"]] == [{"post_id": 1}, {"post_id": 1}]


@pytest.mark.parametrize("post_id", [1, 2**63 - 1])
def test_agent_run_accepts_sqlite_id_edges(client, board, monkeypatch, post_id):
    use_model(monkeypatch, FakeToolModel(messages=iter([{"intent": "thread_summary", "post_id": 2}, "끝", "끝"])))
    response = post(client, request="#3 댓글을 요약해줘", post_id=post_id)
    assert response.status_code == 200
    data = response.get_json()
    assert [step["args"] for step in data["steps"]] == [{"post_id": post_id}] * 2
    assert [step["ok"] for step in data["steps"]] == [post_id == 1] * 2
    if post_id != 1:
        assert data["failures"] == [
            "get_post: 게시글을 찾을 수 없습니다", "summarize_thread: 게시글을 찾을 수 없습니다",
        ]


@pytest.mark.parametrize(("draft", "error"), [
    ({"body": "가" * 5001}, "초안 body는 5000자 이하여야 합니다"),
    ({"title": "가" * 201}, "초안 title은 200자 이하여야 합니다"),
    ({"tags": ["가"] * 21}, "초안 tags는 20개 이하여야 합니다"),
    ({"tags": ["가" * 51]}, "초안 태그는 각각 50자 이하여야 합니다"),
])
def test_agent_run_rejects_draft_over_limits(client, monkeypatch, draft, error):
    use_model(monkeypatch, FakeToolModel(messages=iter([])))
    monkeypatch.setattr(run, "run_request", lambda *args, **kwargs: {"unexpected": "reached agent"})
    response = post(client, request="제목과 태그를 추천해줘", draft=draft)
    assert response.status_code == 400
    assert response.get_json() == {"error": error}


def test_agent_run_accepts_draft_at_limits_and_omits_unknown_fields(client, board, monkeypatch):
    model = FakeToolModel(messages=iter([
        {"intent": "writing_help"}, "끝", "끝", {"improved_title": "추천 제목", "message": "추천합니다."},
    ]))
    use_model(monkeypatch, model)
    draft = {"title": "제" * 200, "body": "본" * 5000, "tags": ["태" * 50] * 20}
    response = post(client, request="제목과 태그를 추천해줘", draft={**draft, "unknown": "OVERSIZE" * 10000})
    assert response.status_code == 200
    messages = model.calls[1]["input"]
    assert "OVERSIZE" not in messages[0].content
    assert draft["body"] in messages[0].content
    step, = response.get_json()["steps"]
    assert (step["tool"], step["ok"], step["args"]) == (
        "suggest_tags", True, {"title": draft["title"], "body": draft["body"]},
    )


def test_agent_run_check_example(client, board, monkeypatch):
    model = FakeToolModel(messages=iter([
        tool_calls(("dup", "detect_duplicate", {"body": EXAMPLE}), ("tag", "suggest_tags", {"body": EXAMPLE})),
        "끝", "끝", {"improved_title": "문맥 교환 비용이 헷갈립니다", "message": "비슷한 글이 있습니다."},
    ]))
    use_model(monkeypatch, model)
    response = post(client, request="이 초안을 점검해줘", mode="check", draft={"title": "", "body": EXAMPLE, "tags": []})
    assert response.status_code == 200
    data = response.get_json()
    assert data["intent"] == "check_draft"
    result = data["result"]
    for key in ("duplicate", "related_posts", "recommendation", "improved_title", "suggested_tags"):
        assert key in result, key
    assert result["improved_title"] == "문맥 교환 비용이 헷갈립니다"
    assert data["answer"].startswith("비슷한 글이 있습니다.")
    assert data["failures"] == []
    assert result["duplicate"]["level"] in {"medium", "high"}
    assert "운영체제" in result["suggested_tags"]
    assert data["tools_used"] == ["detect_duplicate", "suggest_tags", "get_post"]
    assert all(step["ok"] for step in data["steps"])
    assert (data["steps"][-1]["tool"], data["steps"][-1]["args"]) == ("get_post", {"post_id": 1})
    top = result["related_posts"][0]
    assert (top["post_id"], top["title"], top["comment_count"]) == (1, SAMPLE_POSTS[0]["title"], 1)


def test_agent_run_check_reserves_related_detail_after_unrelated_lookups(client, board, monkeypatch):
    calls = [
        (f"get-{post_id}", "get_post", {"post_id": post_id}) for post_id in (2, 3, 4)
    ] + [
        (f"search-{i}", "search_posts", {"keyword": f"프로세스 {i}"}) for i in range(4)
    ]
    use_model(monkeypatch, FakeToolModel(messages=iter([
        tool_calls(*calls), tool_calls(*calls), {"improved_title": "새 제목", "message": "점검했습니다."},
    ])))

    response = post(client, request="이 초안을 점검해줘", mode="check", draft={"body": SAMPLE_POSTS[0]["body"]})

    assert response.status_code == 200
    data = response.get_json()
    assert len(data["steps"]) <= 6
    assert [step["args"]["post_id"] for step in data["steps"][:3]] == [2, 3, 4]
    assert any(
        step["tool"] == "get_post" and step["args"] == {"post_id": 1} and step["ok"]
        for step in data["steps"]
    ), data["steps"]
    top = data["result"]["related_posts"][0]
    assert (top["post_id"], top["comment_count"]) == (1, 1)


def test_agent_run_keeps_both_selections_with_reused_message_id(client, board, monkeypatch, app):
    first = tool_calls(("get", "get_post", {"post_id": 1})).model_copy(update={"id": "reused"})
    second = tool_calls(("summary", "summarize_thread", {"post_id": 1})).model_copy(update={"id": "reused"})
    use_model(monkeypatch, FakeToolModel(messages=iter([
        {"intent": "thread_summary"}, first, second, "끝",
    ])))
    app.config["PROPAGATE_EXCEPTIONS"] = False
    saved_messages = []
    run_graph = graph.run_graph

    async def capture_messages(*args, **kwargs):
        state = await run_graph(*args, **kwargs)
        saved_messages.extend(state["messages"])
        return state

    monkeypatch.setattr(graph, "run_graph", capture_messages)
    response = post(client, request="#1 댓글을 요약해줘", post_id=1)

    assert response.status_code == 200
    assert response.get_json()["result"] == {"post": SAMPLE_POSTS[0], "summary": "가짜 답변"}
    selections = [message for message in saved_messages if isinstance(message, AIMessage) and message.tool_calls]
    assert [message.tool_calls for message in selections] == [first.tool_calls, second.tool_calls]
    assert selections[0].id == first.id
    assert selections[1].id and selections[1].id != selections[0].id


@pytest.mark.parametrize(("intent", "required"), [
    ("check_draft", {"detect_duplicate", "suggest_tags"}),
    ("duplicate_check", {"detect_duplicate"}),
    ("writing_help", {"suggest_tags"}),
    ("rag_qa", {"rag_ask"}),
    ("thread_summary", {"get_post", "summarize_thread"}),
])
def test_agent_run_reserves_steps_for_required_tools(client, board, monkeypatch, intent, required):
    searches = (
        tool_calls((f"search-{i}", "search_posts", {"keyword": f"프로세스 {i}"}))
        for i in count()
    )
    routes = [] if intent == "check_draft" else [{"intent": intent}]
    use_model(monkeypatch, FakeToolModel(messages=chain(routes, searches)))
    draft = {"title": SAMPLE_POSTS[0]["title"], "body": SAMPLE_POSTS[0]["body"]}
    body = {"request": draft["body"], "draft": draft}
    if intent == "check_draft":
        body["mode"] = "check"
    elif intent == "thread_summary":
        body["post_id"] = 1

    response = post(client, **body)

    assert response.status_code == 200
    data = response.get_json()
    assert data["intent"] == intent
    assert required <= set(data["tools_used"])
    assert 0 < len(data["steps"]) <= 6
    assert all(step["source"] == "rules" for step in data["steps"] if step["tool"] in required)
    if intent == "check_draft":
        result = data["result"]
        assert "get_post" in data["tools_used"]
        assert result["duplicate"] is not None
        assert result["related_posts"][0]["post_id"] == 1
        assert result["related_posts"][0]["comment_count"] == 1
        assert result["improved_title"] == draft["title"]
        assert "운영체제" in result["suggested_tags"]


def test_agent_run_writes_no_logs_in_repo(client, board, monkeypatch, app):
    logs = Path(REPO_ROOT) / "data" / "logs"
    before = sorted(p.name for p in logs.glob("*")) if logs.exists() else []
    use_model(monkeypatch, FakeToolModel(messages=iter([{"intent": "rag_qa"}])))
    assert post(client, request="프로세스 스레드").status_code == 200
    after = sorted(p.name for p in logs.glob("*")) if logs.exists() else []
    assert after == before
    assert Path(app.config["AGENT_LOG_PATH"]).exists()


@pytest.mark.parametrize(("name", "args"), [
    ("get_post", {"post_id": 2**64}),
    ("get_post", {"post_id": -(2**63) - 1}),
    ("search_posts", {"keyword": "RAG", "limit": 2**64}),
    ("detect_duplicate", {"body": "초안", "k": 10**30}),
    pytest.param("get_post", {"post_id": 1, "nested": {2**64: "v"}}, id="dict-key"),
    pytest.param("get_post", {"post_id": 1, "s": {2**64}}, id="set"),
    pytest.param("get_post", {"post_id": 1, "s": frozenset({2**64})}, id="frozenset"),
])
def test_agent_run_rejects_llm_tool_args_outside_int64_without_500(client, board, monkeypatch, name, args):
    use_model(monkeypatch, FakeToolModel(messages=iter([
        {"intent": "rag_qa"}, tool_calls(("huge", name, args)), "끝", "끝", "끝",
    ])))

    response = post(client, request="프로세스 스레드 글 찾아줘")

    assert response.status_code == 200
    data = response.get_json()
    assert all(step["tool"] != name or step["args"] != args for step in data["steps"])
    assert any(f"tool 선택 LLM 실패 ({name})" in failure and "정수 범위" in failure for failure in data["failures"])


@pytest.mark.parametrize("bad_arg", [
    pytest.param(cyclic_dict(), id="cycle"),
    pytest.param(object(), id="object"),
    pytest.param(deeply_nested_dict(), id="depth"),
])
def test_agent_run_rejects_unserializable_llm_tool_args(client, board, monkeypatch, bad_arg):
    use_model(monkeypatch, FakeToolModel(messages=iter([
        {"intent": "rag_qa"},
        tool_calls(("bad", "get_post", {"post_id": 1, "extra": bad_arg}),
                   ("ok", "get_post", {"post_id": 2})),
    ])))

    response = post(client, request="프로세스 스레드 글 찾아줘")

    assert response.status_code == 200
    data = response.get_json()
    assert [step["args"] for step in data["steps"] if step["tool"] == "get_post"] == [{"post_id": 2}]
    assert any(failure.startswith("tool 선택 LLM 실패 (get_post): ") for failure in data["failures"])


def test_agent_run_keeps_other_calls_after_checkpoint_value_error(client, board, monkeypatch):
    serialize = graph._checkpoint_serializer.dumps_typed

    def reject_bad_call(message):
        if any(call["id"] == "bad" for call in message.tool_calls):
            raise ValueError("체크포인트에 저장할 수 없는 호출")
        return serialize(message)

    monkeypatch.setattr(graph._checkpoint_serializer, "dumps_typed", reject_bad_call)
    use_model(monkeypatch, FakeToolModel(messages=iter([
        {"intent": "rag_qa"},
        tool_calls(("bad", "get_post", {"post_id": 1}), ("ok", "get_post", {"post_id": 2})),
    ])))

    response = post(client, request="프로세스 스레드 글 찾아줘")

    assert response.status_code == 200
    data = response.get_json()
    assert [step["args"] for step in data["steps"] if step["tool"] == "get_post"] == [{"post_id": 2}]
    assert "tool 선택 LLM 실패 (get_post): 인자를 체크포인트에 저장할 수 없습니다" in data["failures"]


@pytest.mark.parametrize(("field", "value"), [
    pytest.param("additional_kwargs", {2**64: "v"}, id="dict-key"),
    pytest.param("additional_kwargs", {"s": {2**64}}, id="set"),
    pytest.param("additional_kwargs", {"s": frozenset({2**64})}, id="frozenset"),
    pytest.param("additional_kwargs", {"o": object()}, id="object"),
    pytest.param("additional_kwargs", cyclic_dict(), id="cycle"),
    pytest.param("usage_metadata", {"input_tokens": 2**64, "output_tokens": 1, "total_tokens": 2**64}, id="usage"),
    pytest.param("example", 2**64, id="example"),
    pytest.param("provider_extra", 2**64, id="extra"),
    pytest.param("response_metadata", {"nested": [{"n": 2**64}]}, id="nested-response"),
])
def test_agent_run_reports_unserializable_selection_fields(client, board, monkeypatch, field, value):
    selection = AIMessage(
        content="", tool_calls=[{"id": "ok", "name": "get_post", "args": {"post_id": 1}}],
        **{field: value},
    )
    use_model(monkeypatch, FakeToolModel(messages=iter([{"intent": "rag_qa"}, selection])))

    response = post(client, request="프로세스 스레드 글 찾아줘")

    assert response.status_code == 200
    data = response.get_json()
    assert "get_post" in data["tools_used"]
    assert f"tool 선택 LLM 실패: 저장할 수 없는 값이 있어 버린 필드: {field}" in data["failures"]


@pytest.mark.parametrize(("request_text", "intent"), [
    ("#18446744073709551616 TCP 관련 글 찾아줘", "rag_qa"),
    ("#0 #18446744073709551616 댓글 요약해줘", "thread_summary"),
    ("#0 프로세스 글 찾아줘", "rag_qa"),
    ("이슈 #0 관련 글 찾아줘", "rag_qa"),
    ("#0 댓글 요약해줘", "thread_summary"),
    ("#18446744073709551616 댓글 요약해줘", "thread_summary"),
    ("18446744073709551616번 글 댓글 요약해줘", "thread_summary"),
    ("18446744073709551616 번 글 댓글 요약해줘", "thread_summary"),
])
def test_agent_run_ignores_out_of_range_post_numbers_in_request_text(client, board, monkeypatch, request_text, intent):
    model = FakeToolModel(messages=iter([{"intent": intent}]))
    use_model(monkeypatch, model)

    response = post(client, request=request_text)

    assert response.status_code == 200
    data = response.get_json()
    assert data["intent"] == intent
    assert "대상 글 번호: 없음\n" in model.calls[0]["input"]
    assert all("post_id" not in step["args"] for step in data["steps"])


def test_agent_run_does_not_repeat_same_failure(client, board, monkeypatch):
    def broken():
        raise llm.LLMError("GEMINI_API_KEY가 설정되지 않았습니다")

    monkeypatch.setattr(chat_model, "make_chat_model", broken)
    for body in (
        {"request": "이 초안을 점검해줘", "mode": "check", "draft": {"body": EXAMPLE}},
        {"request": "#1 댓글 요약해줘"},
    ):
        response = post(client, **body)
        assert response.status_code == 200
        failures = response.get_json()["failures"]
        assert len(failures) == len(set(failures)), failures


def test_agent_run_skips_zero_and_uses_next_post_number(client, board, monkeypatch):
    monkeypatch.setattr(chat_model, "make_chat_model", lambda: (_ for _ in ()).throw(llm.LLMError("키 없음")))

    response = post(client, request="#0 말고 #1 댓글 요약해줘")

    assert response.status_code == 200
    data = response.get_json()
    assert data["intent"] == "thread_summary"
    assert data["result"]["post"] == SAMPLE_POSTS[0]
