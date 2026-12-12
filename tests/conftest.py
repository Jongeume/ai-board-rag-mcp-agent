import pytest

from app import create_app, llm
from app.db import init_db
from app.rag import embeddings


@pytest.fixture(autouse=True)
def _no_real_gemini(monkeypatch):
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

    monkeypatch.setattr(llm, "_call_gemini", block_call)
    monkeypatch.setattr(embeddings, "_call_embed", block_embed)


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
