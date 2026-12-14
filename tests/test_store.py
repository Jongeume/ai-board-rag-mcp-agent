import inspect
from contextlib import closing

import psycopg
import pytest

from app import db, repo
from app.rag import store
from app.rag.documents import build_chunks
from scripts import build_index as build_index_script
from tests.fakes import SAMPLE_POSTS, drain, drop_index, fake_embed, make_index, seed_sample_posts


MISSING_MESSAGE = "검색 색인이 없습니다. scripts/build_index.py 를 먼저 실행하세요"
MISMATCH_MESSAGE = "검색 색인이 현재 임베딩 설정과 맞지 않습니다. scripts/build_index.py 로 다시 만드세요"
INVALID_EMBED_MESSAGE = "색인에 사용할 임베딩 개수 또는 차원이 올바르지 않습니다"


@pytest.fixture
def sample_url(pg_url):
    seed_sample_posts(pg_url)
    return pg_url


def _stored_chunks(url):
    with closing(db.connect(url)) as conn:
        return conn.execute("""
            SELECT id, post_id, chunk_index, text, embedding::text, embed_model
            FROM chunks
            ORDER BY post_id, chunk_index
        """).fetchall()


def test_build_index_counts_and_metadata(sample_url):
    with closing(db.connect(sample_url)) as conn, conn.transaction():
        conn.execute("DELETE FROM post_tags WHERE post_id = 3")
        posts = repo.list_posts_full(conn)[:3]
    chunks = build_chunks(posts)

    result = store.build_index(posts, fake_embed, sample_url)

    assert result == {"posts": len(posts), "chunks": len(chunks), "model": "gemini-embedding-001", "dim": 768}
    with closing(db.connect(sample_url)) as conn:
        rows = conn.execute("SELECT embed_model, vector_dims(embedding) AS dim FROM chunks").fetchall()
        stamps = conn.execute("SELECT id, indexed_at, updated_at FROM posts ORDER BY id").fetchall()
    assert rows == [{"embed_model": result["model"], "dim": 768}] * len(chunks)
    assert all(row["indexed_at"] == row["updated_at"] for row in stamps[:3])
    assert all(row["indexed_at"] is None for row in stamps[3:])
    assert store.indexed_models(sample_url) == [result["model"]]
    query = fake_embed(["TCP 패킷 재전송"], "query")[0]
    assert store.search(sample_url, query, k=1)[0]["tags"] == []


@pytest.mark.integration
def test_comment_during_embedding_leaves_post_pending(sample_url):
    with closing(db.connect(sample_url)) as conn:
        posts = repo.list_posts_full(conn)
        original = conn.execute("SELECT updated_at FROM posts WHERE id = 1").fetchone()["updated_at"]

    def embed(texts, task):
        with closing(db.connect(sample_url)) as conn:
            repo.add_comment(conn, 1, "테스터", "임베딩 중 작성한 댓글")
        return fake_embed(texts, task)

    store.build_index(posts, embed, sample_url)

    with closing(db.connect(sample_url)) as conn:
        stamps = conn.execute("SELECT indexed_at, updated_at FROM posts ORDER BY id").fetchall()
    assert stamps[0]["indexed_at"] < stamps[0]["updated_at"]
    assert stamps[0]["indexed_at"] == original
    assert all(row["indexed_at"] == row["updated_at"] for row in stamps[1:])


def test_rebuilding_removes_old_chunks(sample_url):
    make_index(SAMPLE_POSTS, sample_url)

    remaining = SAMPLE_POSTS[:1]
    result = make_index(remaining, sample_url)

    rows = _stored_chunks(sample_url)
    assert result["chunks"] == len(rows) == len(build_chunks(remaining))
    assert [f"{row['post_id']}-{row['chunk_index']}" for row in rows] == [
        chunk["chunk_id"] for chunk in build_chunks(remaining)
    ]


def test_search_has_no_url_prefix_branch():
    assert "postgresql://" not in inspect.getsource(store.search)


def test_search_after_dropping_index_is_missing(sample_url):
    make_index(SAMPLE_POSTS, sample_url)
    drop_index(sample_url)

    with pytest.raises(store.IndexMissingError) as error:
        store.search(sample_url, [1.0])

    assert str(error.value) == MISSING_MESSAGE


def test_search_before_any_build_is_missing(sample_url):
    with pytest.raises(store.IndexMissingError) as error:
        store.search(sample_url, [1.0])

    assert str(error.value) == MISSING_MESSAGE
    assert store.search(sample_url, [1.0], k=0) == []


def test_search_dimension_mismatch(sample_url):
    make_index(SAMPLE_POSTS, sample_url)

    with pytest.raises(store.IndexMismatchError) as error:
        store.search(sample_url, [1.0] * 769)

    assert str(error.value) == MISMATCH_MESSAGE


@pytest.mark.parametrize("wrong_count", [False, True])
def test_build_index_rejects_wrong_dimension_without_touching_db(sample_url, wrong_count):
    make_index(SAMPLE_POSTS, sample_url)
    before = _stored_chunks(sample_url)

    def embed(texts, task):
        if wrong_count:
            return fake_embed(texts[:-1], task)
        vectors = fake_embed(texts, task)
        return [*vectors[:-1], vectors[-1][:21]]

    with pytest.raises(ValueError, match=INVALID_EMBED_MESSAGE):
        store.build_index(SAMPLE_POSTS, embed, sample_url)

    assert _stored_chunks(sample_url) == before


def test_build_index_rolls_back_failed_insert(sample_url):
    make_index(SAMPLE_POSTS, sample_url)
    before = _stored_chunks(sample_url)
    missing_post = dict(SAMPLE_POSTS[1], id=999)

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        make_index([SAMPLE_POSTS[0], missing_post], sample_url)

    assert _stored_chunks(sample_url) == before


def test_search_ranks_by_cosine_and_keeps_best_chunk_per_post(sample_url):
    posts = [dict(SAMPLE_POSTS[0], body="문맥 " * 300), *SAMPLE_POSTS[1:3]]
    chunks = build_chunks(posts)
    assert [chunk["chunk_id"] for chunk in chunks] == ["1-0", "1-1", "1-2", "2-0", "3-0"]

    def embed(texts, task):
        assert texts == [chunk["text"] for chunk in chunks]
        assert task == "document"
        vectors = [[4.0, 3.0], [2.0, 0.0], [3.0, 4.0], [1.0, 2.0], [-1.0, 0.0]]
        return [vector + [0.0] * 766 for vector in vectors]

    store.build_index(posts, embed, sample_url)
    query = [1.0] + [0.0] * 767
    hits = store.search(sample_url, query, k=2)
    assert [hit["post_id"] for hit in hits] == [1, 2]
    assert hits[0] == {
        "post_id": 1,
        "title": posts[0]["title"],
        "tags": posts[0]["tags"],
        "score": pytest.approx(1.0),
        "chunk_id": "1-1",
        "text": chunks[1]["text"],
    }
    with closing(db.connect(sample_url)) as conn:
        rows = conn.execute("""
            SELECT post_id, chunk_index, embedding <=> %s::vector AS distance FROM chunks
        """, (str(query),)).fetchall()
    distances = {f"{row['post_id']}-{row['chunk_index']}": row["distance"] for row in rows}
    assert [hit["score"] for hit in hits] == pytest.approx([1 - distances[hit["chunk_id"]] for hit in hits])
    assert hits[1]["score"] == pytest.approx(1 / (5 ** 0.5))


def test_sample_post_ranking_thresholds(sample_url):
    make_index(SAMPLE_POSTS, sample_url)
    question, unrelated = fake_embed(["문맥 교환 비용", "오늘 점심 메뉴"], "query")

    hits = store.search(sample_url, question, k=2)

    assert hits[0]["post_id"] == SAMPLE_POSTS[0]["id"]
    assert hits[0]["score"] - hits[1]["score"] >= 0.2
    assert store.search(sample_url, unrelated, k=1)[0]["score"] < 0.3


def test_search_empty_index(pg_url):
    result = make_index([], pg_url)

    assert result["posts"] == result["chunks"] == 0
    assert _stored_chunks(pg_url) == []
    assert store.search(pg_url, fake_embed(["문맥"], "query")[0]) == []


def test_search_empty_index_after_removing_chunks(sample_url):
    make_index(SAMPLE_POSTS, sample_url)
    make_index([], sample_url)

    assert store.search(sample_url, [1.0]) == []


def test_script_builds_index_from_db(sample_url, capsys):
    assert build_index_script.main(["--db", sample_url]) == 0

    expected_chunks = len(build_chunks(SAMPLE_POSTS))
    stdout = capsys.readouterr().out
    assert f"게시글 {len(SAMPLE_POSTS)}개" in stdout
    assert "scripts/worker.py 로 처리하세요" in stdout
    assert drain(sample_url) == len(SAMPLE_POSTS)
    chunks = _stored_chunks(sample_url)
    assert len(chunks) == expected_chunks
    assert {chunk["embed_model"] for chunk in chunks} == {"gemini-embedding-001"}
    query = fake_embed(["문맥 교환 비용"], "query")[0]
    assert store.search(sample_url, query)[0]["post_id"] == SAMPLE_POSTS[0]["id"]
    with closing(db.connect(sample_url)) as conn:
        stored = repo.list_posts_full(conn)
    expected = [dict(post, tags=sorted(post["tags"])) for post in SAMPLE_POSTS]
    assert stored == expected


def test_script_reports_unreachable_db(sample_url, capsys):
    make_index(SAMPLE_POSTS, sample_url)
    before = _stored_chunks(sample_url)
    url = "postgresql://board:board@127.0.0.1:1/x"

    assert build_index_script.main(["--db", url]) == 1

    captured = capsys.readouterr()
    assert len(captured.out.splitlines()) == 1
    assert "Traceback" not in captured.out + captured.err
    assert _stored_chunks(sample_url) == before
