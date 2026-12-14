import os
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

import psycopg
from flask import current_app, g
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types import TypeInfo


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_URL = "postgresql://board:board@localhost:5432/board"
_SCHEMA_LOCK = 687631204114


def resolve_repo_path(value: str) -> str:
    if Path(value).is_absolute():
        return value
    return str(REPO_ROOT / value)


def default_database_url() -> str:
    return os.getenv("DATABASE_URL", "").strip() or DEFAULT_DATABASE_URL


def mask_database_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        if parts.scheme not in {"postgresql", "postgres"}:
            return "***"
        netloc = parts.netloc
        if parts.password is not None:
            userinfo, host = netloc.rsplit("@", 1)
            netloc = f"{userinfo.split(':', 1)[0]}:***@{host}"
        query = parse_qsl(parts.query, keep_blank_values=True)
        if any(key == "password" for key, _ in query):
            query_string = urlencode(
                [(key, "***" if key == "password" else value) for key, value in query], safe="*"
            )
        else:
            query_string = parts.query
        masked = f"{parts.scheme}://{netloc}{parts.path}"
        return f"{masked}?{query_string}" if query_string else masked
    except ValueError:
        return "***"


def connect(url: str) -> psycopg.Connection:
    conn = psycopg.connect(url, row_factory=dict_row, autocommit=False, connect_timeout=5)
    try:
        if TypeInfo.fetch(conn, "vector") is not None:
            register_vector(conn)
    except Exception:
        conn.close()
        raise
    return conn


def lock_schema(conn: psycopg.Connection) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK,))


def has_posts_table(conn: psycopg.Connection) -> bool:
    row = conn.execute("SELECT to_regclass(format('%I.posts', current_schema())) IS NOT NULL AS present").fetchone()
    return row["present"]


def _recreate_tables(conn: psycopg.Connection) -> None:
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    schema = conn.execute("SELECT current_schema() AS name").fetchone()["name"]
    for table in ("index_jobs", "chunks", "post_tags", "comments", "tags", "posts"):
        conn.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(schema, table)))
    conn.execute("""
        CREATE TABLE posts (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            author TEXT NOT NULL,
            created_at TIMESTAMP(0) NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            indexed_at TIMESTAMPTZ
        )
    """)
    conn.execute("""
        CREATE TABLE comments (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            post_id BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
            author TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TIMESTAMP(0) NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE tags (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            name TEXT NOT NULL UNIQUE
        )
    """)
    conn.execute("""
        CREATE TABLE post_tags (
            post_id BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
            tag_id BIGINT NOT NULL REFERENCES tags(id),
            PRIMARY KEY (post_id, tag_id)
        )
    """)
    conn.execute("""
        CREATE TABLE chunks (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            post_id BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
            chunk_index INT NOT NULL,
            text TEXT NOT NULL,
            embedding vector(768) NOT NULL,
            embed_model TEXT NOT NULL,
            UNIQUE (post_id, chunk_index)
        )
    """)
    conn.execute("CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)")
    conn.execute("""
        CREATE TABLE index_jobs (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            post_id BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'done', 'failed')),
            attempts INT NOT NULL DEFAULT 0,
            next_run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            locked_until TIMESTAMPTZ,
            last_error TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    conn.execute("CREATE UNIQUE INDEX index_jobs_one_pending ON index_jobs (post_id) WHERE status = 'pending'")


def init_db(url: str, conn: psycopg.Connection | None = None) -> None:
    if conn is not None:
        _recreate_tables(conn)
        return

    with closing(connect(url)) as conn, conn.transaction():
        lock_schema(conn)
        _recreate_tables(conn)


def ensure_schema(conn: psycopg.Connection) -> None:
    lock_schema(conn)
    if not has_posts_table(conn):
        _recreate_tables(conn)


def get_db() -> psycopg.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE_URL"])
    return g.db


def close_db(_error: BaseException | None = None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()
