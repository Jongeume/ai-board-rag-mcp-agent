import os
from contextlib import closing
from datetime import datetime
from pathlib import Path

from pgvector import Vector
from psycopg import Connection

from app import db
from app.rag import embeddings
from app.rag.documents import build_chunks


EMBED_DIM = 768
_MISSING = "검색 색인이 없습니다. scripts/build_index.py 를 먼저 실행하세요"
_MISMATCH = "검색 색인이 현재 임베딩 설정과 맞지 않습니다. scripts/build_index.py 로 다시 만드세요"
_SEARCH_SQL = """
    WITH candidates AS (
        SELECT post_id, chunk_index, text, embedding <=> %s AS distance
        FROM chunks
        ORDER BY distance
        LIMIT %s
    ),
    best_per_post AS (
        SELECT DISTINCT ON (post_id) post_id, chunk_index, text, 1 - distance AS score
        FROM candidates
        ORDER BY post_id, distance, chunk_index
    )
    SELECT best.post_id, posts.title,
           ARRAY(
               SELECT tags.name
               FROM post_tags JOIN tags ON tags.id = post_tags.tag_id
               WHERE post_tags.post_id = best.post_id
               ORDER BY tags.name COLLATE "C"
           ) AS tags,
           best.score, best.post_id || '-' || best.chunk_index AS chunk_id, best.text
    FROM best_per_post AS best
    JOIN posts ON posts.id = best.post_id
    ORDER BY best.score DESC, best.post_id
    LIMIT %s
"""


class IndexMissingError(Exception):
    pass


class IndexMismatchError(Exception):
    pass


def current_embed_model() -> str:
    return os.getenv("GEMINI_EMBED_MODEL", "").strip() or embeddings.DEFAULT_EMBED_MODEL


def _indexed_models(conn: Connection) -> list[str]:
    return [row["embed_model"] for row in conn.execute("SELECT DISTINCT embed_model FROM chunks ORDER BY embed_model")]


def indexed_models(url: str) -> list[str]:
    with closing(db.connect(url)) as conn:
        return _indexed_models(conn)


def _replace_chunks(
    conn: Connection, rows: list[tuple[int, int, str, Vector]], model: str, updated_at_by_id: dict[int, datetime]
) -> None:
    # Serialize full rebuilds so concurrent DELETEs each see the preceding rebuild's rows.
    conn.execute("LOCK TABLE chunks IN SHARE ROW EXCLUSIVE MODE")
    conn.execute("DELETE FROM chunks")
    _insert_chunks(conn, rows, model)
    conn.execute("""
        UPDATE posts AS p SET indexed_at = s.updated_at
        FROM unnest(%s::bigint[], %s::timestamptz[]) AS s(id, updated_at)
        WHERE p.id = s.id
    """, (list(updated_at_by_id), list(updated_at_by_id.values())))


def _insert_chunks(conn: Connection, rows: list[tuple[int, int, str, Vector]], model: str) -> None:
    with conn.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO chunks (post_id, chunk_index, text, embedding, embed_model)
            VALUES (%s, %s, %s, %s, %s)
        """, ((*row, model) for row in rows))


def replace_post_chunks(conn: Connection, post_id: int, rows: list[tuple[int, int, str, Vector]], model: str) -> None:
    conn.execute("DELETE FROM chunks WHERE post_id = %s", (post_id,))
    _insert_chunks(conn, rows, model)


def chunk_rows(chunks: list[dict], vectors: list[list[float]]) -> list[tuple[int, int, str, Vector]]:
    if len(vectors) != len(chunks) or any(len(vector) != EMBED_DIM for vector in vectors):
        raise ValueError("색인에 사용할 임베딩 개수 또는 차원이 올바르지 않습니다")

    return [
        (chunk["metadata"]["post_id"], int(chunk["chunk_id"].rsplit("-", 1)[1]), chunk["text"], Vector(vector))
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]


def build_index(posts: list[dict], embed, url: str) -> dict:
    chunks = build_chunks(posts)
    model = current_embed_model()
    with closing(db.connect(url)) as conn:
        snapshot = conn.execute(
            "SELECT id, updated_at FROM posts WHERE id = ANY(%s)", ([post["id"] for post in posts],)
        ).fetchall()
    updated_at_by_id = {row["id"]: row["updated_at"] for row in snapshot}
    vectors = embed([chunk["text"] for chunk in chunks], "document") if chunks else []
    rows = chunk_rows(chunks, vectors)
    with closing(db.connect(url)) as conn, conn.transaction():
        _replace_chunks(conn, rows, model, updated_at_by_id)

    return {"posts": len(posts), "chunks": len(chunks), "model": model, "dim": EMBED_DIM}


def search(url: str | Path, query_vector: list[float], k: int = 5) -> list[dict]:
    url = str(url)
    # 임시 : 이름 정리(database_url)는 feat/agent-goal-loop 와 merge 뒤 v2 마무리에서
    if not url.startswith(("postgresql://", "postgres://")):
        raise IndexMissingError(_MISSING)
    if k <= 0:
        return []

    with closing(db.connect(url)) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        models = _indexed_models(conn)
        if not models:
            status = conn.execute("""
                SELECT EXISTS (SELECT 1 FROM posts) AS has_posts,
                       EXISTS (SELECT 1 FROM posts WHERE indexed_at IS NOT NULL) AS has_indexed_posts
            """).fetchone()
            if status["has_posts"] and not status["has_indexed_posts"]:
                raise IndexMissingError(_MISSING)
            return []
        if len(query_vector) != EMBED_DIM or models != [current_embed_model()]:
            raise IndexMismatchError(_MISMATCH)

        candidate_limit = k * 4
        conn.execute("SELECT set_config('hnsw.ef_search', greatest(40, %s)::text, true)", (candidate_limit,))
        return conn.execute(_SEARCH_SQL, (Vector(query_vector), candidate_limit, k)).fetchall()
