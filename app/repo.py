from contextlib import contextmanager
from datetime import datetime

from psycopg import Connection

from app.rag import jobs


def normalize_tags(raw: list[str] | str | None) -> list[str]:
    if isinstance(raw, str):
        raw = raw.split(",")
    tags = (tag.strip() for tag in raw or [])
    return list(dict.fromkeys(tag for tag in tags if tag))


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


@contextmanager
def _write_transaction(conn: Connection, commit: bool):
    if not commit:
        yield
        return

    with conn.transaction():
        yield
    # A prior read may have started an implicit transaction. The block above
    # releases its savepoint in that case, so commit the outer transaction too.
    conn.commit()


def _format_created_at(row: dict) -> dict:
    return dict(row, created_at=row["created_at"].isoformat(timespec="seconds"))


def create_post(
    conn: Connection,
    title: str,
    body: str,
    author: str,
    tags: list[str],
    created_at: str | None = None,
    commit: bool = True,
) -> int:
    if created_at is None:
        created_at = now_iso()

    with _write_transaction(conn, commit):
        post_id = conn.execute(
            "INSERT INTO posts (title, body, author, created_at) VALUES (%s, %s, %s, %s) RETURNING id",
            (title, body, author, created_at),
        ).fetchone()["id"]
        for tag in dict.fromkeys(tags):
            conn.execute(
                "INSERT INTO tags (name) VALUES (%s) ON CONFLICT (name) DO NOTHING",
                (tag,),
            )
            conn.execute(
                "INSERT INTO post_tags (post_id, tag_id) SELECT %s, id FROM tags WHERE name = %s",
                (post_id, tag),
            )
        jobs.enqueue(conn, post_id)
    return post_id


def add_comment(
    conn: Connection,
    post_id: int,
    author: str,
    body: str,
    created_at: str | None = None,
    commit: bool = True,
) -> int:
    if created_at is None:
        created_at = now_iso()

    with _write_transaction(conn, commit):
        comment_id = conn.execute(
            "INSERT INTO comments (post_id, author, body, created_at) VALUES (%s, %s, %s, %s) RETURNING id",
            (post_id, author, body, created_at),
        ).fetchone()["id"]
        conn.execute("""
            UPDATE posts SET updated_at = GREATEST(now(), updated_at + interval '1 microsecond')
            WHERE id = %s
        """, (post_id,))
        jobs.enqueue(conn, post_id)
    return comment_id


def _get_tags(conn: Connection, post_id: int) -> list[str]:
    rows = conn.execute(
        """
        SELECT tags.name
        FROM post_tags JOIN tags ON tags.id = post_tags.tag_id
        WHERE post_tags.post_id = %s
        ORDER BY tags.name COLLATE "C"
        """,
        (post_id,),
    )
    return [row["name"] for row in rows]


def list_posts(conn: Connection) -> list[dict]:
    rows = conn.execute("""
        SELECT posts.id, posts.title, posts.author, posts.created_at,
               (SELECT COUNT(*) FROM comments WHERE comments.post_id = posts.id) AS comment_count
        FROM posts
        ORDER BY posts.created_at DESC, posts.id DESC
    """)
    return [dict(_format_created_at(row), tags=_get_tags(conn, row["id"])) for row in rows]


def get_post(conn: Connection, post_id: int) -> dict | None:
    if not -(2**63) <= post_id < 2**63:
        return None

    row = conn.execute(
        "SELECT id, title, body, author, created_at FROM posts WHERE id = %s",
        (post_id,),
    ).fetchone()
    if row is None:
        return None

    comments = conn.execute(
        """
        SELECT id, author, body, created_at
        FROM comments
        WHERE post_id = %s
        ORDER BY created_at, id
        """,
        (post_id,),
    )
    return dict(_format_created_at(row), tags=_get_tags(conn, post_id), comments=[_format_created_at(c) for c in comments])


def list_posts_full(conn: Connection) -> list[dict]:
    rows = conn.execute("SELECT id FROM posts ORDER BY id")
    return [get_post(conn, row["id"]) for row in rows]
