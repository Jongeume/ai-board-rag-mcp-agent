from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from app import llm
from app.agent import chat_model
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


def test_agent_run_without_chat_model_still_200(client, board, monkeypatch):
    def broken():
        raise llm.LLMError("GEMINI_API_KEY가 설정되지 않았습니다")

    monkeypatch.setattr(chat_model, "make_chat_model", broken)
    response = post(client, request="프로세스 스레드 글 찾아줘")
    assert response.status_code == 200
    assert set(response.get_json()) == RESULT_KEYS


def test_agent_run_check_example(client, board, monkeypatch):
    model = FakeToolModel(messages=iter([
        tool_calls(("dup", "detect_duplicate", {"body": EXAMPLE}), ("tag", "suggest_tags", {"body": EXAMPLE})),
        "끝", {"improved_title": "문맥 교환 비용이 헷갈립니다", "message": "비슷한 글이 있습니다."},
    ]))
    use_model(monkeypatch, model)
    response = post(client, request="이 초안을 점검해줘", mode="check", draft={"title": "", "body": EXAMPLE, "tags": []})
    assert response.status_code == 200
    data = response.get_json()
    assert data["intent"] == "check_draft"
    result = data["result"]
    for key in ("duplicate", "related_posts", "recommendation", "improved_title", "suggested_tags"):
        assert key in result, key
    assert data["tools_used"]
    assert result["related_posts"][0]["post_id"] == 1


def test_agent_run_writes_no_logs_in_repo(client, board, monkeypatch, app):
    logs = Path(REPO_ROOT) / "data" / "logs"
    before = sorted(p.name for p in logs.glob("*")) if logs.exists() else []
    use_model(monkeypatch, FakeToolModel(messages=iter([{"intent": "rag_qa"}])))
    assert post(client, request="프로세스 스레드").status_code == 200
    after = sorted(p.name for p in logs.glob("*")) if logs.exists() else []
    assert after == before
    assert Path(app.config["AGENT_LOG_PATH"]).exists()
