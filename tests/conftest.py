import os
from contextlib import closing
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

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


@pytest.fixture(scope="session")
def pg_server():
    default = "postgresql://board:board@localhost:5432/board_test"
    url = os.getenv("TEST_DATABASE_URL", "").strip() or default
    try:
        try:
            conn = psycopg.connect(url, autocommit=True, connect_timeout=5)
        except psycopg.OperationalError:
            # libpq may omit SQLSTATE when the requested database does not exist.
            # Check the catalog through the maintenance database before creating it.
            dbname = psycopg.conninfo.conninfo_to_dict(url).get("dbname", "board_test")
            with psycopg.connect(url, dbname="postgres", autocommit=True, connect_timeout=5) as maintenance:
                if not maintenance.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone():
                    try:
                        maintenance.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
                    except psycopg.errors.DuplicateDatabase:
                        pass
            conn = psycopg.connect(url, autocommit=True, connect_timeout=5)
        with conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    except psycopg.Error as error:
        pytest.fail(f"PostgreSQL 에 연결할 수 없습니다: {error} docker 로 띄우세요 (README)")
    return url


@pytest.fixture
def empty_pg_url(pg_server):
    schema = f"t_{uuid4().hex[:12]}"
    identifier = sql.Identifier(schema)
    parts = urlsplit(pg_server)
    options = dict(parse_qsl(parts.query, keep_blank_values=True))
    options["options"] = f"{options.get('options', '')} -csearch_path={schema},public".strip()
    query = urlencode(options, safe=",")
    url = f"postgresql://{parts.netloc}{parts.path}?{query}"

    with closing(psycopg.connect(pg_server, autocommit=True, connect_timeout=5)) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
        try:
            yield url
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))


@pytest.fixture
def pg_url(empty_pg_url):
    init_db(empty_pg_url)
    return empty_pg_url


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    for item in items:
        if "pg_server" in getattr(item, "fixturenames", ()) and item.get_closest_marker("integration") is None:
            item.add_marker(pytest.mark.integration)


@pytest.fixture
def app(pg_url, tmp_path):
    return create_app({
        "DATABASE": pg_url,
        "TESTING": True,
        "RAG_INDEX_PATH": str(tmp_path / "chroma"),
        "TOOL_LOG_PATH": str(tmp_path / "tool_calls.jsonl"),
        "AGENT_LOG_PATH": str(tmp_path / "agent_runs.jsonl"),
    })


@pytest.fixture
def client(app):
    return app.test_client()
