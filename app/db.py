import os
import sqlite3
from contextlib import closing
from pathlib import Path

from flask import current_app, g


REPO_ROOT = Path(__file__).resolve().parents[1]


def resolve_repo_path(value: str) -> str:
    if Path(value).is_absolute():
        return value
    return str(REPO_ROOT / value)


def default_db_path() -> str:
    value = os.environ.get("DATABASE_PATH", "")
    if not value.strip():
        return str(REPO_ROOT / "instance" / "board.db")
    return resolve_repo_path(value)


def connect(db_path: str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _recreate_tables(conn: sqlite3.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS post_tags")
    conn.execute("DROP TABLE IF EXISTS comments")
    conn.execute("DROP TABLE IF EXISTS tags")
    conn.execute("DROP TABLE IF EXISTS posts")
    conn.execute("""
        CREATE TABLE posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            author TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL REFERENCES posts(id),
            author TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        )
    """)
    conn.execute("""
        CREATE TABLE post_tags (
            post_id INTEGER NOT NULL REFERENCES posts(id),
            tag_id INTEGER NOT NULL REFERENCES tags(id),
            PRIMARY KEY (post_id, tag_id)
        )
    """)


def init_db(db_path: str, conn: sqlite3.Connection | None = None) -> None:
    if conn is not None:
        _recreate_tables(conn)
        return

    with closing(connect(db_path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _recreate_tables(conn)


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_error: BaseException | None = None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()
