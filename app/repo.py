import sqlite3
from contextlib import nullcontext
from datetime import datetime


def normalize_tags(raw: list[str] | str | None) -> list[str]:
    if isinstance(raw, str):
        raw = raw.split(",")
    tags = (tag.strip() for tag in raw or [])
    return list(dict.fromkeys(tag for tag in tags if tag))


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def create_post(
    conn: sqlite3.Connection,
    title: str,
    body: str,
    author: str,
    tags: list[str],
    created_at: str | None = None,
    commit: bool = True,
) -> int:
    if created_at is None:
        created_at = now_iso()

    with conn if commit else nullcontext():
        post_id = conn.execute(
            "INSERT INTO posts (title, body, author, created_at) VALUES (?, ?, ?, ?)",
            (title, body, author, created_at),
        ).lastrowid
        for tag in dict.fromkeys(tags):
            conn.execute(
                "INSERT INTO tags (name) VALUES (?) ON CONFLICT (name) DO NOTHING",
                (tag,),
            )
            conn.execute(
                "INSERT INTO post_tags (post_id, tag_id) SELECT ?, id FROM tags WHERE name = ?",
                (post_id, tag),
            )
    return post_id


def add_comment(
    conn: sqlite3.Connection,
    post_id: int,
    author: str,
    body: str,
    created_at: str | None = None,
    commit: bool = True,
) -> int:
    if created_at is None:
        created_at = now_iso()

    with conn if commit else nullcontext():
        comment_id = conn.execute(
            "INSERT INTO comments (post_id, author, body, created_at) VALUES (?, ?, ?, ?)",
            (post_id, author, body, created_at),
        ).lastrowid
    return comment_id


def _get_tags(conn: sqlite3.Connection, post_id: int) -> list[str]:
    rows = conn.execute(
        """
        SELECT tags.name
        FROM post_tags JOIN tags ON tags.id = post_tags.tag_id
        WHERE post_tags.post_id = ?
        ORDER BY tags.name
        """,
        (post_id,),
    )
    return [row["name"] for row in rows]


def list_posts(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""
        SELECT posts.id, posts.title, posts.author, posts.created_at,
               (SELECT COUNT(*) FROM comments WHERE comments.post_id = posts.id) AS comment_count
        FROM posts
        ORDER BY posts.created_at DESC, posts.id DESC
    """)
    return [dict(row, tags=_get_tags(conn, row["id"])) for row in rows]


def get_post(conn: sqlite3.Connection, post_id: int) -> dict | None:
    if not -(2**63) <= post_id < 2**63:
        return None

    row = conn.execute(
        "SELECT id, title, body, author, created_at FROM posts WHERE id = ?",
        (post_id,),
    ).fetchone()
    if row is None:
        return None

    comments = conn.execute(
        """
        SELECT id, author, body, created_at
        FROM comments
        WHERE post_id = ?
        ORDER BY created_at, id
        """,
        (post_id,),
    )
    return dict(row, tags=_get_tags(conn, post_id), comments=[dict(comment) for comment in comments])


def list_posts_full(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id FROM posts ORDER BY id")
    return [get_post(conn, row["id"]) for row in rows]
