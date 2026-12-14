from contextlib import closing
from datetime import datetime

import pytest
from chromadb.errors import NotFoundError

from app import db, repo
from app.rag import embeddings, store
from app.rag.documents import build_chunks
from scripts import build_index as build_index_script
from tests.fakes import SAMPLE_POSTS, fake_embed, make_index, seed_sample_posts


pytestmark = pytest.mark.integration


MISSING_MESSAGE = "검색 색인이 없습니다. scripts/build_index.py 를 먼저 실행하세요"
MISMATCH_MESSAGE = "검색 색인이 현재 임베딩 설정과 맞지 않습니다. scripts/build_index.py 로 다시 만드세요"


def test_build_index_counts_and_metadata(tmp_path):
    path = tmp_path / "chroma"
    posts = SAMPLE_POSTS[:2] + [dict(SAMPLE_POSTS[2], tags=[])]
    chunks = build_chunks(posts)

    result = store.build_index(posts, fake_embed, path)

    assert result == {
        "posts": len(posts),
        "chunks": len(chunks),
        "model": "gemini-embedding-001",
        "dim": len(fake_embed(["문맥"], "query")[0]),
    }
    client = store._client(path)
    assert client.get_settings().anonymized_telemetry is False
    collection = client.get_collection("posts", embedding_function=None)
    assert collection.count() == len(chunks)
    assert collection.metadata["hnsw:space"] == "cosine"
    assert collection.metadata["dim"] == result["dim"]
    assert collection.metadata["embed_model"] == result["model"]
    built_at = collection.metadata["built_at"]
    assert datetime.fromisoformat(built_at).isoformat(timespec="seconds") == built_at
    rows = collection.get(include=["metadatas"])
    metadata = dict(zip(rows["ids"], rows["metadatas"], strict=True))
    assert metadata["2-0"] == {"post_id": 2, "title": posts[1]["title"], "tags": posts[1]["tags"], "chunk_index": 0}
    query = fake_embed(["TCP 패킷 재전송"], "query")[0]
    assert store.search(path, query, k=1)[0]["tags"] == []


def test_rebuilding_removes_old_chunks(tmp_path):
    path = tmp_path / "chroma"
    make_index(SAMPLE_POSTS, path)

    remaining = SAMPLE_POSTS[:1]
    result = make_index(remaining, path)

    collection = store._client(path).get_collection("posts", embedding_function=None)
    assert result["chunks"] == collection.count() == len(build_chunks(remaining))
    assert collection.get(include=[])["ids"] == [chunk["chunk_id"] for chunk in build_chunks(remaining)]


def test_search_persists_after_client_cache_clear(tmp_path):
    path = tmp_path / "chroma"
    make_index(SAMPLE_POSTS, path)
    query = fake_embed(["문맥 교환 비용"], "query")[0]
    client = store._client(path)
    before = store.search(path, query, k=3)

    store._clients.clear()
    client.close()

    assert store._client(path) is not client
    assert store.search(path, query, k=3) == before


def test_search_missing_path_does_not_create_it(tmp_path):
    path = tmp_path / "missing" / "chroma"

    with pytest.raises(store.IndexMissingError) as error:
        store.search(path, [1.0])

    assert str(error.value) == MISSING_MESSAGE
    assert not path.parent.exists()


def test_search_missing_collection(tmp_path):
    path = tmp_path / "chroma"
    client = store._client(path)
    with pytest.raises(NotFoundError):
        client.get_collection("posts", embedding_function=None)

    with pytest.raises(store.IndexMissingError) as error:
        store.search(path, [1.0])

    assert str(error.value) == MISSING_MESSAGE
    assert client.list_collections() == []


def test_search_dimension_mismatch(tmp_path):
    path = tmp_path / "chroma"
    result = make_index(SAMPLE_POSTS, path)

    with pytest.raises(store.IndexMismatchError) as error:
        store.search(path, [1.0] * (result["dim"] + 1))

    assert str(error.value) == MISMATCH_MESSAGE


def test_search_chroma_dimension_error_uses_same_message(tmp_path):
    path = tmp_path / "chroma"
    collection = store._client(path).create_collection(
        "posts", embedding_function=None, metadata={"hnsw:space": "cosine", "dim": 2}
    )
    collection.add(ids=["1-0"], embeddings=[[1.0, 0.0, 0.0]])

    with pytest.raises(store.IndexMismatchError) as error:
        store.search(path, [1.0, 0.0])

    assert str(error.value) == MISMATCH_MESSAGE


def test_search_ranks_by_cosine_and_keeps_best_chunk_per_post(tmp_path):
    path = tmp_path / "chroma"
    posts = [dict(SAMPLE_POSTS[0], body="문맥 " * 300), *SAMPLE_POSTS[1:3]]
    chunks = build_chunks(posts)
    assert [chunk["chunk_id"] for chunk in chunks] == ["1-0", "1-1", "1-2", "2-0", "3-0"]

    def embed(texts, task):
        assert texts == [chunk["text"] for chunk in chunks]
        assert task == "document"
        return [[4.0, 3.0], [2.0, 0.0], [3.0, 4.0], [1.0, 2.0], [-1.0, 0.0]]

    store.build_index(posts, embed, path)
    query = [1.0, 0.0]
    hits = store.search(path, query, k=2)
    assert [hit["post_id"] for hit in hits] == [1, 2]
    assert hits[0] == {
        "post_id": 1,
        "title": posts[0]["title"],
        "tags": posts[0]["tags"],
        "score": pytest.approx(1.0),
        "chunk_id": "1-1",
        "text": chunks[1]["text"],
    }
    collection = store._client(path).get_collection("posts", embedding_function=None)
    raw = collection.query(query_embeddings=[query], n_results=len(chunks), include=["distances"])
    distances = dict(zip(raw["ids"][0], raw["distances"][0], strict=True))
    assert [hit["score"] for hit in hits] == pytest.approx([1 - distances[hit["chunk_id"]] for hit in hits])
    assert hits[1]["score"] == pytest.approx(1 / (5 ** 0.5))


def test_sample_post_ranking_thresholds(tmp_path):
    path = tmp_path / "chroma"
    make_index(SAMPLE_POSTS, path)
    question, unrelated = fake_embed(["문맥 교환 비용", "오늘 점심 메뉴"], "query")

    hits = store.search(path, question, k=2)

    assert hits[0]["post_id"] == SAMPLE_POSTS[0]["id"]
    assert hits[0]["score"] - hits[1]["score"] >= 0.2
    assert store.search(path, unrelated, k=1)[0]["score"] < 0.3


def test_search_empty_index(tmp_path):
    path = tmp_path / "chroma"

    result = make_index([], path)

    assert result["posts"] == result["chunks"] == 0
    assert store._client(path).get_collection("posts", embedding_function=None).count() == 0
    assert store.search(path, fake_embed(["문맥"], "query")[0]) == []


def test_script_builds_index_from_db(db_path, tmp_path, capsys):
    seed_sample_posts(db_path)
    out = tmp_path / "chroma"

    assert build_index_script.main(["--db", str(db_path), "--out", str(out)], embed=fake_embed) == 0

    expected_chunks = len(build_chunks(SAMPLE_POSTS))
    stdout = capsys.readouterr().out
    assert f"게시글 {len(SAMPLE_POSTS)}개" in stdout
    assert f"chunk {expected_chunks}개" in stdout
    assert "gemini-embedding-001" in stdout
    assert out.is_dir()
    assert store._client(out).get_collection("posts", embedding_function=None).count() == expected_chunks
    with closing(db.connect(db_path)) as conn:
        stored = repo.list_posts_full(conn)
    expected = [dict(post, tags=sorted(post["tags"])) for post in SAMPLE_POSTS]
    assert stored == expected


def test_script_resolves_relative_out_against_repo_root(db_path, tmp_path, monkeypatch):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(db, "REPO_ROOT", tmp_path)

    assert build_index_script.main(["--db", str(db_path), "--out", "index/chroma"], embed=fake_embed) == 0

    assert (tmp_path / "index" / "chroma").is_dir()
    assert not (cwd / "index").exists()


@pytest.mark.parametrize("configured_out, expected_out", [("custom/chroma", "custom/chroma"), ("  ", "data/chroma")])
def test_script_uses_index_env_default(db_path, tmp_path, monkeypatch, configured_out, expected_out):
    seed_sample_posts(db_path)
    monkeypatch.setattr(build_index_script, "load_dotenv", lambda: None)
    monkeypatch.setattr(db, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RAG_INDEX_PATH", configured_out)
    monkeypatch.setenv("GEMINI_EMBED_MODEL", "test-model")
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)

    assert build_index_script.main(["--db", str(db_path)]) == 0

    collection = store._client(tmp_path / expected_out).get_collection("posts", embedding_function=None)
    assert collection.metadata["embed_model"] == "test-model"


def test_script_missing_db_leaves_no_output(tmp_path, capsys):
    db_path = tmp_path / "missing" / "board.db"
    out = tmp_path / "chroma"

    assert build_index_script.main(["--db", str(db_path), "--out", str(out)], embed=fake_embed) == 1

    assert capsys.readouterr().out.splitlines() == [f"DB 파일이 없습니다: {db_path}"]
    assert not db_path.parent.exists()
    assert not out.exists()
