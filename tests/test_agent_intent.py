import asyncio

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from app import llm
from app.agent import chat_model
from app.agent.intent import RouteDecision, classify_rules, extract_keyword, extract_post_id, route
from tests.fakes import FakeToolModel


@pytest.mark.parametrize(
    ("request_text", "draft", "mode", "post_id", "expected_intent", "expected_id", "keyword"),
    [
        ("프로세스와 스레드 차이를 설명한 글을 찾아줘", None, None, None, "rag_qa", None, "설명"),
        ("이 질문을 새 글로 올려도 될까?", None, None, None, "duplicate_check", None, "올려도"),
        ("제목과 태그를 추천해줘", None, None, None, "writing_help", None, "추천"),
        ("#3 게시글 댓글 흐름을 정리해줘", None, None, None, "thread_summary", 3, "댓글"),
        ("3번 글 요약해줘", None, None, None, "thread_summary", 3, "요약"),
        ("이 게시글 댓글 흐름을 정리해줘", None, None, 7, "thread_summary", 7, "댓글"),
        ("이 게시글 댓글 흐름을 정리해줘", None, None, None, "thread_summary", None, "댓글"),
        ("#3 게시글 댓글 흐름을 정리해줘", None, None, 7, "thread_summary", 7, "댓글"),
        ("댓글 요약", {"body": "초안 본문"}, "check", None, "check_draft", None, "check"),
        ("제목과 태그를 추천해줘", {"body": "  "}, "check", None, "writing_help", None, "제목"),
        ("프로세스 스레드 차이 정리한 글 추천해줘", None, None, None, "rag_qa", None, None),
        ("제목에 TCP 들어간 글 찾아줘", None, None, None, "rag_qa", None, "찾아"),
        ("TCP 관련 글이 이미 있나요?", None, None, None, "rag_qa", None, "있나"),
    ],
)
def test_classify_rules(request_text, draft, mode, post_id, expected_intent, expected_id, keyword):
    result = classify_rules(request_text, draft, mode, post_id)

    assert result["intent"] == expected_intent
    assert result["post_id"] == expected_id
    if keyword is None:
        assert not result["matched"]
    else:
        assert keyword in result["matched"]


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [
        ("12번 게시글 댓글 요약", 12),
        ("제12번 글 요약", 12),
        ("#３ 댓글 요약", 3),
        ("게시판12 번 글 요약", 12),
        ("#0 #5", 5),
        ("#18446744073709551616 #7", 7),
        ("제18446744073709551616번 게시글 #7", 7),
        ("#9223372036854775807", 2**63 - 1),
        ("#9223372036854775808", None),
        ("2026년 계획", None),
    ],
)
def test_extract_post_id(request_text, expected):
    assert extract_post_id(request_text) == expected


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [
        ("프로세스와 스레드 차이를 설명한 글을 찾아줘", "프로세스"),
        ("이 그 저 글 게시글 질문 좀 해줘 알려줘 찾아줘 정리해줘", None),
        ("TCP 프로세스와", "프로세스"),
        ("#0 #18446744073709551616 댓글 요약해줘", "댓글"),
        ("(#１２３) #０", None),
        ("#３번 #TCP", "#TCP"),
        ("가" * 110 + "는", "가" * 100),
    ],
)
def test_extract_keyword(request_text, expected):
    assert extract_keyword(request_text) == expected


def test_route_check_mode_skips_model():
    model = FakeToolModel(messages=iter([RouteDecision(intent="duplicate_check")]))

    result = route({"request": "댓글 요약", "mode": "check", "draft": {"body": "초안 본문"}}, model)

    assert result["intent"] == "check_draft"
    assert result["route_source"] == "mode"
    assert not result.get("failures")
    assert model.calls == []


@pytest.mark.parametrize(
    ("post_id", "decision", "expected_id"),
    [
        (None, RouteDecision(intent="duplicate_check"), None),
        (None, {"intent": "thread_summary", "post_id": 3, "reason": "댓글 요약"}, 3),
        (7, RouteDecision(intent="thread_summary", post_id=3), 7),
    ],
)
def test_route_uses_one_structured_call(post_id, decision, expected_id):
    model = FakeToolModel(messages=iter([decision]))
    state = {"request": "이 글을 봐줘", "post_id": post_id, "draft": {"body": "초안 본문"}}

    result = route(state, model)

    assert result["intent"] == RouteDecision.model_validate(decision).intent
    assert result["post_id"] == expected_id
    assert result["route_source"] == "llm"
    assert not result.get("failures")
    call, = model.calls
    assert call["schema"] is RouteDecision
    assert "이 글을 봐줘" in call["input"]
    assert f"대상 글 번호: {post_id if post_id is not None else '없음'}" in call["input"]
    assert "초안 본문 유무: 있음" in call["input"]


@pytest.mark.parametrize(
    "response",
    [
        RuntimeError("라우터 오류"),
        {"intent": "unknown"},
        {"intent": "thread_summary", "post_id": "3"},
        None,
    ],
)
def test_route_falls_back_to_rules(response):
    model = None if response is None else FakeToolModel(messages=iter([response]))
    state = {"request": "#3 게시글 댓글 흐름을 정리해줘", "failures": ["이전 실패"]}

    result = route(state, model)

    assert result["intent"] == "thread_summary"
    assert result["post_id"] == 3
    assert result["route_source"] == "rules"
    assert "댓글" in result["matched"]
    failure, = result["failures"]
    prefix = "요청 분류 LLM 실패, 규칙으로 분류: "
    if isinstance(response, RuntimeError):
        assert failure == prefix + "라우터 오류"
    elif response is None:
        assert failure == prefix + "채팅 모델을 사용할 수 없습니다"
    else:
        assert failure.startswith(prefix + "1 validation error for RouteDecision")
    assert state["failures"] == ["이전 실패"]
    if model is not None:
        assert len(model.calls) == 1


def test_fake_tool_model_uses_one_script_across_call_types():
    tool_call = AIMessage(content="", tool_calls=[{"name": "get_post", "args": {"post_id": 1}, "id": "call-1"}])
    decision = RouteDecision(intent="rag_qa")
    model = FakeToolModel(messages=iter([
        tool_call,
        decision,
        {"intent": "writing_help"},
        RuntimeError("구조화 실패"),
        AIMessage(content="응답"),
        RuntimeError("채팅 실패"),
    ]))

    assert isinstance(model, GenericFakeChatModel)
    assert model.bind_tools([]) is model
    assert model.invoke("도구 선택").tool_calls == tool_call.tool_calls
    structured = model.with_structured_output(RouteDecision)
    assert structured.invoke("분류") is decision
    assert asyncio.run(structured.ainvoke("다시 분류")) == {"intent": "writing_help"}
    with pytest.raises(RuntimeError) as exc:
        structured.invoke("실패할 분류")
    assert str(exc.value) == "구조화 실패"
    assert asyncio.run(model.ainvoke("응답 작성")).content == "응답"
    with pytest.raises(RuntimeError) as exc:
        asyncio.run(model.ainvoke("실패할 채팅"))
    assert str(exc.value) == "채팅 실패"
    end = model.invoke("대본 소진")
    assert end.content == "끝"
    assert end.tool_calls == []
    assert len(model.calls) == 7


@pytest.mark.usefixtures("allow_chat_model_factory")
@pytest.mark.parametrize("key", ["", "  "])
def test_make_chat_model_requires_key(monkeypatch, key):
    monkeypatch.setenv("GEMINI_API_KEY", key)

    with pytest.raises(llm.LLMError) as exc:
        chat_model.make_chat_model()

    assert str(exc.value) == "GEMINI_API_KEY가 설정되지 않았습니다"


@pytest.mark.usefixtures("allow_chat_model_factory")
@pytest.mark.parametrize("model_name", ["gemini-test-model", " "])
def test_make_chat_model_configures_gemini(monkeypatch, model_name):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setenv("GEMINI_MODEL", model_name)

    model = chat_model.make_chat_model()

    assert isinstance(model, ChatGoogleGenerativeAI)
    assert model.model == llm.current_model()
    assert model.max_retries == 0
    assert model.timeout == 30


def test_conftest_blocks_chat_model_factory():
    with pytest.raises(pytest.fail.Exception) as exc:
        chat_model.make_chat_model()

    assert str(exc.value) == "실제 채팅 모델 생성 금지"
