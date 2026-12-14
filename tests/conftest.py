import pytest

from app import create_app, llm
from app.agent import chat_model
from app.db import init_db
from app.rag import embeddings


@pytest.fixture(autouse=True)
def _no_real_gemini(monkeypatch):
    real_make_chat_model = chat_model.make_chat_model
    monkeypatch.setenv("GEMINI_API_KEY", "")
    for name in (
        "RAG_MIN_SCORE",
        "DUP_HIGH",
        "DUP_MEDIUM",
        "GEMINI_EMBED_MODEL",
        "RAG_INDEX_PATH",
        "TOOL_LOG_PATH",
        "AGENT_LOG_PATH",
    ):
        monkeypatch.delenv(name, raising=False)

    def block_call(*args, **kwargs):
        pytest.fail("실제 Gemini 호출 금지")

    def block_embed(*args, **kwargs):
        pytest.fail("실제 임베딩 호출 금지")

    def block_chat_model(*args, **kwargs):
        pytest.fail("실제 채팅 모델 생성 금지")

    monkeypatch.setattr(llm, "_call_gemini", block_call)
    monkeypatch.setattr(embeddings, "_call_embed", block_embed)
    monkeypatch.setattr(chat_model, "make_chat_model", block_chat_model)
    return real_make_chat_model


@pytest.fixture
def allow_chat_model_factory(monkeypatch, _no_real_gemini):
    monkeypatch.setattr(chat_model, "make_chat_model", _no_real_gemini)


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    init_db(str(path))
    return path


@pytest.fixture
def app(db_path, tmp_path):
    return create_app({
        "DATABASE": str(db_path),
        "TESTING": True,
        "RAG_INDEX_PATH": str(tmp_path / "chroma"),
        "TOOL_LOG_PATH": str(tmp_path / "tool_calls.jsonl"),
        "AGENT_LOG_PATH": str(tmp_path / "agent_runs.jsonl"),
    })


@pytest.fixture
def client(app):
    return app.test_client()
