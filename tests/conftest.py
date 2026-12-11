import pytest

from app import create_app, llm
from app.db import init_db


@pytest.fixture(autouse=True)
def _no_real_gemini(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")

    def block_call(*args, **kwargs):
        pytest.fail("실제 Gemini 호출 금지")

    monkeypatch.setattr(llm, "_call_gemini", block_call)


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    init_db(str(path))
    return path


@pytest.fixture
def app(db_path):
    return create_app({"DATABASE": str(db_path), "TESTING": True})


@pytest.fixture
def client(app):
    return app.test_client()
