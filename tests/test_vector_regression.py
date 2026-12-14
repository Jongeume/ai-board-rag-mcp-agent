import json
import math
import sys
from contextlib import closing
from datetime import date
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import pytest
from pgvector import Vector

from app import db, repo
from app.rag import embeddings, store
from app.rag.documents import build_chunks
from app.seed import seed_database
from scripts import build_index as build_index_script, seed as seed_script
from tests import fakes


pytestmark = pytest.mark.integration


def _exact_search(chunks, query, k):
    best_scores = {}
    query_norm = math.hypot(*query)
    for post_id, vector in chunks:
        score = math.sumprod(query, vector) / (query_norm * math.hypot(*vector))
        best_scores[post_id] = max(score, best_scores.get(post_id, -math.inf))
    return sorted(best_scores.items(), key=lambda row: (-row[1], row[0]))[:k]


def test_hnsw_matches_exact_search_on_seed30(pg_url):
    seed_database(pg_url, db.REPO_ROOT / "seed" / "posts.json", date(2026, 12, 11))
    with closing(db.connect(pg_url)) as conn:
        posts = repo.list_posts_full(conn)
    assert len(posts) == 30
    store.build_index(posts, fakes.hash_embed, pg_url)
    with closing(db.connect(pg_url)) as conn:
        chunks = [
            (row["post_id"], json.loads(row["embedding"]))
            for row in conn.execute("SELECT post_id, embedding::text FROM chunks")
        ]

    parts = urlsplit(pg_url)
    options = dict(parse_qsl(parts.query, keep_blank_values=True))
    options["options"] = f"{options.get('options', '')} -cenable_seqscan=off".strip()
    hnsw_url = parts._replace(query=urlencode(options, quote_via=quote)).geturl()
    questions = [post["title"] for post in posts[:5]] + [
        "문맥 교환 비용", "RAG 청크", "TCP 재전송", "오늘 점심 메뉴", "BFS 큐",
    ]
    queries = fakes.hash_embed(questions, "query")

    with closing(db.connect(hnsw_url)) as conn:
        for k in (5, 10):
            plan = conn.execute("EXPLAIN " + store._SEARCH_SQL, (Vector(queries[0]), k * 4, k)).fetchall()
            assert any("Index Scan using chunks_embedding_hnsw" in row["QUERY PLAN"] for row in plan), plan

    for question, query in zip(questions, queries, strict=True):
        for k in (5, 10):
            hits = store.search(hnsw_url, query, k=k)
            exact = _exact_search(chunks, query, k)
            assert [hit["post_id"] for hit in hits] == [post_id for post_id, score in exact], (question, k)
            for hit, (_, score) in zip(hits, exact, strict=True):
                assert abs(hit["score"] - score) < 1e-5


def test_chunk_level_ranking_margin_and_unrelated_query(pg_url):
    fakes.seed_sample_posts(pg_url)
    fakes.make_index(fakes.SAMPLE_POSTS, pg_url)
    question = fakes.fake_embed(["문맥 교환 비용"], "query")[0]
    unrelated = fakes.fake_embed(["오늘 점심 메뉴"], "query")[0]
    score_sql = """
        SELECT post_id, chunk_index, 1 - (embedding <=> %s) AS score
        FROM chunks
        ORDER BY score DESC
    """

    with closing(db.connect(pg_url)) as conn:
        rows = conn.execute(score_sql, (Vector(question),)).fetchall()
        unrelated_rows = conn.execute(score_sql, (Vector(unrelated),)).fetchall()

    assert len(rows) == len(build_chunks(fakes.SAMPLE_POSTS))
    assert rows[0]["post_id"] == 1
    assert rows[0]["score"] - rows[1]["score"] >= 0.2
    assert max(row["score"] for row in unrelated_rows) < 0.3


def test_embed_model_mismatch_is_detected(pg_url, client, monkeypatch, capsys):
    fakes.seed_sample_posts(pg_url)
    fakes.make_index(fakes.SAMPLE_POSTS, pg_url)
    monkeypatch.setenv("GEMINI_EMBED_MODEL", "other-model")
    monkeypatch.setattr(embeddings, "embed_texts", fakes.fake_embed)
    question = "문맥 교환 비용"
    query = fakes.fake_embed([question], "query")[0]
    message = "검색 색인이 현재 임베딩 설정과 맞지 않습니다. scripts/build_index.py 로 다시 만드세요"

    with pytest.raises(store.IndexMismatchError, match=message):
        store.search(pg_url, query)
    response = client.post("/api/rag/ask", json={"question": question})
    assert response.status_code == 503
    assert response.get_json() == {"error": message}

    assert build_index_script.main(["--db", pg_url]) == 0
    stdout = capsys.readouterr().out
    assert "gemini-embedding-001 → other-model" in stdout
    assert "전체 재색인" in stdout
    fakes.drain(pg_url)
    assert store.indexed_models(pg_url) == ["other-model"]
    assert store.search(pg_url, query)[0]["post_id"] == fakes.SAMPLE_POSTS[0]["id"]


def test_seed30_initial_load(pg_url, monkeypatch):
    fakes.seed_sample_posts(pg_url)
    monkeypatch.setattr(sys, "argv", ["scripts/seed.py", "--db", pg_url, "--reset"])
    assert seed_script.main() == 0
    assert build_index_script.main(["--db", pg_url]) == 0
    fakes.drain(pg_url)

    with closing(db.connect(pg_url)) as conn:
        posts = repo.list_posts_full(conn)
        assert len(posts) >= 30
        assert posts[0]["id"] == 1
        assert conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"] == len(build_chunks(posts))
        assert conn.execute("""
            SELECT count(*) AS n FROM posts WHERE indexed_at IS DISTINCT FROM updated_at
        """).fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM index_jobs WHERE status <> 'done'").fetchone()["n"] == 0
        done = conn.execute("SELECT post_id FROM index_jobs WHERE status = 'done'")
        assert {row["post_id"] for row in done} == {post["id"] for post in posts}
