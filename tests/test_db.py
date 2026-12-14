from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import psycopg
import pytest
from pgvector import Vector
from psycopg import sql

from app import create_app, db as db_mod
from app.db import REPO_ROOT, connect, init_db
from app.repo import add_comment, create_post


TABLES = {"posts", "comments", "tags", "post_tags", "chunks", "index_jobs"}


def _tables(conn):
    return {
        row["table_name"]
        for row in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
        )
    }


def test_init_db_creates_all_tables(pg_url):
    with closing(connect(pg_url)) as conn:
        assert _tables(conn) == TABLES
        columns = {
            row["column_name"]: (row["data_type"], row["is_nullable"])
            for row in conn.execute("""
                SELECT column_name, data_type, is_nullable FROM information_schema.columns
                WHERE table_schema = current_schema() AND table_name = 'posts'
            """)
        }
        assert columns["updated_at"] == ("timestamp with time zone", "NO")
        assert columns["indexed_at"] == ("timestamp with time zone", "YES")
        indexes = {
            row["indexname"]: row["indexdef"]
            for row in conn.execute("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()")
        }
        assert "USING hnsw" in indexes["chunks_embedding_hnsw"]
        assert "vector_cosine_ops" in indexes["chunks_embedding_hnsw"]
        assert "index_jobs_one_pending" in indexes


def test_index_jobs_allows_one_pending_per_post(pg_url):
    with closing(connect(pg_url)) as conn, conn.transaction():
        post_id = create_post(conn, "t", "b", "a", [], commit=False)
        conn.execute("INSERT INTO index_jobs (post_id) VALUES (%s)", (post_id,))
        conn.execute("INSERT INTO index_jobs (post_id, status) VALUES (%s, 'done')", (post_id,))
        with pytest.raises(psycopg.errors.UniqueViolation), conn.transaction():
            conn.execute("INSERT INTO index_jobs (post_id) VALUES (%s)", (post_id,))
        rows = conn.execute("SELECT status FROM index_jobs ORDER BY id")
        assert [row["status"] for row in rows] == ["pending", "done"]


def test_init_db_resets_data_and_identity(pg_url):
    with closing(connect(pg_url)) as conn, conn.transaction():
        post_id = create_post(conn, "t", "b", "a", ["os"], commit=False)
        add_comment(conn, post_id, "a", "c", commit=False)
        conn.execute(
            "INSERT INTO chunks (post_id, chunk_index, text, embedding, embed_model) VALUES (%s, 0, 't', %s, 'test')",
            (post_id, Vector([1.0] + [0.0] * 767)),
        )
        conn.execute("INSERT INTO index_jobs (post_id) VALUES (%s)", (post_id,))

    init_db(pg_url)
    with closing(connect(pg_url)) as conn, conn.transaction():
        for table in TABLES:
            row = conn.execute(sql.SQL("SELECT COUNT(*) AS count FROM {}").format(sql.Identifier(table))).fetchone()
            assert row["count"] == 0
        assert create_post(conn, "new", "b", "a", [], commit=False) == 1


def test_create_app_uses_config_database(app, pg_url):
    assert app.config["DATABASE"] == pg_url


def test_create_app_initializes_empty_schema(empty_pg_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", empty_pg_url)
    assert create_app({"TESTING": True}).config["DATABASE"] == empty_pg_url
    with closing(connect(empty_pg_url)) as conn:
        assert "posts" in _tables(conn)
        conn.commit()
        assert create_post(conn, "keep", "b", "a", []) == 1

    create_app({"DATABASE": empty_pg_url, "TESTING": True})
    with closing(connect(empty_pg_url)) as conn:
        assert conn.execute("SELECT title FROM posts").fetchone() == {"title": "keep"}


def test_concurrent_create_app_initializes_once(empty_pg_url):
    start = Barrier(2)

    def start_app():
        start.wait(timeout=10)
        return create_app({"DATABASE": empty_pg_url, "TESTING": True})

    with ThreadPoolExecutor(max_workers=2) as executor:
        apps = [executor.submit(start_app) for _ in range(2)]
        for app in apps:
            assert app.result(timeout=15).config["DATABASE"] == empty_pg_url

    with closing(connect(empty_pg_url)) as conn:
        assert _tables(conn) == TABLES


def test_default_database_url_rules(monkeypatch):
    default = "postgresql://board:board@localhost:5432/board"
    assert db_mod.DEFAULT_DATABASE_URL == default
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert db_mod.default_database_url() == default
    for empty in ("", "   "):
        monkeypatch.setenv("DATABASE_URL", empty)
        assert db_mod.default_database_url() == default
    url = "postgresql://user:pass@localhost/example"
    monkeypatch.setenv("DATABASE_URL", url)
    assert db_mod.default_database_url() == url


def test_resolve_repo_path_for_output(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    absolute = str(tmp_path / "rag.jsonl")
    assert db_mod.resolve_repo_path("data/rag_docs.jsonl") == str(REPO_ROOT / "data" / "rag_docs.jsonl")
    assert db_mod.resolve_repo_path(absolute) == absolute
