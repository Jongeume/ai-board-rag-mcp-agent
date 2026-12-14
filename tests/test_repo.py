from contextlib import closing

from app.db import connect
from app.repo import add_comment, create_post, normalize_tags


def test_normalize_tags_cleans_input():
    assert normalize_tags(" RAG, ,rag , RAG") == ["RAG", "rag"]
    assert normalize_tags(["os", " os ", ""]) == ["os"]
    assert normalize_tags(None) == []


def test_add_comment_bumps_updated_at(pg_url):
    def timestamps(conn, post_id):
        return conn.execute("SELECT updated_at, indexed_at FROM posts WHERE id = %s", (post_id,)).fetchone()

    with closing(connect(pg_url)) as conn:
        post_id = create_post(conn, "t", "b", "a", [])
        before = timestamps(conn, post_id)
        add_comment(conn, post_id, "reader", "comment")

    with closing(connect(pg_url)) as conn:
        after = timestamps(conn, post_id)
        assert after["updated_at"] > before["updated_at"]
        assert after["indexed_at"] is before["indexed_at"] is None
        assert conn.execute("SELECT body FROM comments WHERE post_id = %s", (post_id,)).fetchone() == {
            "body": "comment",
        }
