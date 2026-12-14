from contextlib import closing

import psycopg
import pytest
from langchain_core.messages import AIMessage

from app import db, llm, repo
from app.agent import chat_model
from app.rag import embeddings, jobs
from app.rag.worker import Worker
from tests import fakes
from tests.fakes import FakeToolModel, SAMPLE_POSTS, fake_embed, fake_generate_factory, make_index, seed_sample_posts

pytestmark = pytest.mark.integration


def test_create_post_registers_one_job(client, pg_url):
    response = client.post("/api/posts", json={"title": "새 글", "body": "본문"})
    assert response.status_code == 201
    post_id = response.get_json()["id"]
    query = "SELECT id, status, attempts, locked_until FROM index_jobs WHERE post_id = %s"

    with closing(db.connect(pg_url)) as conn:
        job, = conn.execute(query, (post_id,)).fetchall()
    assert job["status"] == "pending"
    assert job["attempts"] == 0
    assert job["locked_until"] is None

    for body in ("첫 댓글", "두 번째 댓글"):
        response = client.post(f"/api/posts/{post_id}/comments", json={"body": body})
        assert response.status_code == 201

    with closing(db.connect(pg_url)) as conn:
        assert conn.execute(query, (post_id,)).fetchall() == [job]


def test_comment_after_done_registers_new_job(client, pg_url):
    response = client.post("/api/posts", json={"title": "새 글", "body": "본문"})
    assert response.status_code == 201
    post_id = response.get_json()["id"]

    with closing(db.connect(pg_url)) as conn, conn.transaction():
        conn.execute("UPDATE index_jobs SET status = 'done' WHERE post_id = %s", (post_id,))

    response = client.post(f"/api/posts/{post_id}/comments", json={"body": "새 댓글"})
    assert response.status_code == 201
    with closing(db.connect(pg_url)) as conn:
        rows = conn.execute("SELECT status FROM index_jobs WHERE post_id = %s ORDER BY id", (post_id,))
        assert [row["status"] for row in rows] == ["done", "pending"]


def test_comment_updated_at_is_monotonic(pg_url):
    with closing(db.connect(pg_url)) as conn:
        post_id = repo.create_post(conn, "새 글", "본문", "작성자", [])
        with conn.transaction():
            future_stamp = conn.execute("""
                UPDATE posts SET updated_at = now() + interval '1 hour'
                WHERE id = %s RETURNING updated_at
            """, (post_id,)).fetchone()["updated_at"]

        repo.add_comment(conn, post_id, "독자", "새 댓글")
        updated_at = conn.execute(
            "SELECT updated_at FROM posts WHERE id = %s", (post_id,),
        ).fetchone()["updated_at"]
        assert updated_at > future_stamp


def test_failed_post_save_leaves_no_job(pg_url):
    with closing(db.connect(pg_url)) as conn:
        with pytest.raises(psycopg.Error):
            repo.create_post(conn, "새 글", "본문", "작성자", [], created_at="not-a-date")
        assert conn.execute("SELECT count(*) AS count FROM posts").fetchone()["count"] == 0
        assert conn.execute("SELECT count(*) AS count FROM index_jobs").fetchone()["count"] == 0

        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            repo.add_comment(conn, 999, "독자", "댓글")
        assert conn.execute("SELECT count(*) AS count FROM index_jobs").fetchone()["count"] == 0


def test_failed_job_registration_rolls_back_post(client, pg_url, monkeypatch):
    def fail_enqueue(conn, post_id):
        raise psycopg.errors.CheckViolation("색인 작업 등록 실패")

    error = {"error": "서버 오류가 발생했습니다"}
    with monkeypatch.context() as patch:
        patch.setattr(jobs, "enqueue", fail_enqueue)
        response = client.post("/api/posts", json={"title": "새 글", "body": "본문", "tags": ["새 태그"]})
        assert response.status_code == 500
        assert response.get_json() == error

    with closing(db.connect(pg_url)) as conn:
        assert conn.execute("SELECT count(*) AS count FROM posts").fetchone()["count"] == 0
        assert conn.execute("SELECT count(*) AS count FROM post_tags").fetchone()["count"] == 0
        assert conn.execute("SELECT count(*) AS count FROM tags").fetchone()["count"] == 0
        post_id = repo.create_post(conn, "기존 글", "본문", "작성자", [])
        updated_at = conn.execute(
            "SELECT updated_at FROM posts WHERE id = %s", (post_id,),
        ).fetchone()["updated_at"]

    monkeypatch.setattr(jobs, "enqueue", fail_enqueue)
    response = client.post(f"/api/posts/{post_id}/comments", json={"body": "새 댓글"})
    assert response.status_code == 500
    assert response.get_json() == error
    with closing(db.connect(pg_url)) as conn:
        assert conn.execute("SELECT count(*) AS count FROM comments").fetchone()["count"] == 0
        assert conn.execute(
            "SELECT updated_at FROM posts WHERE id = %s", (post_id,),
        ).fetchone()["updated_at"] == updated_at


def test_failed_after_enqueue_rolls_back_job(client, pg_url, monkeypatch):
    enqueue = jobs.enqueue
    seen = []

    def enqueue_then_fail(conn, post_id):
        enqueue(conn, post_id)
        row = conn.execute(
            "SELECT status FROM index_jobs WHERE post_id = %s", (post_id,),
        ).fetchone()
        seen.append(row["status"])
        raise psycopg.errors.CheckViolation("색인 작업 등록 후 실패")

    monkeypatch.setattr(jobs, "enqueue", enqueue_then_fail)
    response = client.post("/api/posts", json={"title": "새 글", "body": "본문"})
    assert response.status_code == 500
    assert seen == ["pending"]
    with closing(db.connect(pg_url)) as conn:
        assert conn.execute("SELECT count(*) AS count FROM posts").fetchone()["count"] == 0
        assert conn.execute("SELECT count(*) AS count FROM index_jobs").fetchone()["count"] == 0


def test_enqueue_all_counts_only_new_pending_jobs(pg_url):
    with closing(db.connect(pg_url)) as conn:
        pending_post = repo.create_post(conn, "대기 중인 글", "본문", "작성자", [])
        done_post = repo.create_post(conn, "완료된 글", "본문", "작성자", [])
        without_job = repo.create_post(conn, "작업 없는 글", "본문", "작성자", [])
        with conn.transaction():
            conn.execute("UPDATE index_jobs SET status = 'done' WHERE post_id = %s", (done_post,))
            conn.execute("DELETE FROM index_jobs WHERE post_id = %s", (without_job,))

        with conn.transaction():
            assert jobs.enqueue_all(conn) == 2
            assert jobs.enqueue_all(conn) == 0
            rows = conn.execute("SELECT post_id FROM index_jobs WHERE status = 'pending' ORDER BY post_id")
            assert [row["post_id"] for row in rows] == [pending_post, done_post, without_job]
            with closing(db.connect(pg_url)) as reader:
                assert reader.execute(
                    "SELECT count(*) AS count FROM index_jobs WHERE status = 'pending'",
                ).fetchone()["count"] == 1


def test_pending_index_count_counts_unindexed_and_stale_posts(pg_url):
    seed_sample_posts(pg_url)
    make_index(SAMPLE_POSTS, pg_url)
    with closing(db.connect(pg_url)) as conn:
        assert jobs.pending_index_count(conn) == 0
        repo.create_post(conn, "색인 전 글", "본문", "작성자", [])
        assert jobs.pending_index_count(conn) == 1
        repo.add_comment(conn, SAMPLE_POSTS[0]["id"], "독자", "색인 후 댓글")
        assert jobs.pending_index_count(conn) == 2


def test_ai_check_shows_pending_index_count(client, app, pg_url, monkeypatch):
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)
    monkeypatch.setattr(llm, "generate", fake_generate_factory("가짜 답변"))
    seed_sample_posts(pg_url)
    make_index(SAMPLE_POSTS, app.config["DATABASE_URL"])
    response = client.post("/api/posts", json={"title": "색인 전 글", "body": "본문"})
    assert response.status_code == 201

    draft = {"title": "", "body": SAMPLE_POSTS[0]["body"], "tags": []}
    model = FakeToolModel(messages=iter([
        AIMessage(content="", tool_calls=[
            {"id": "dup", "name": "detect_duplicate", "args": {"body": draft["body"]}},
            {"id": "tag", "name": "suggest_tags", "args": {"body": draft["body"]}},
        ]),
        AIMessage(content="", tool_calls=[
            {"id": "detail", "name": "get_post", "args": {"post_id": SAMPLE_POSTS[0]["id"]}},
        ]),
        {"improved_title": "문맥 교환 비용이 헷갈립니다", "message": "비슷한 글이 있습니다."},
    ]))
    monkeypatch.setattr(chat_model, "make_chat_model", lambda: model)

    response = client.post("/api/agent/run", json={"request": "이 초안을 점검해줘", "mode": "check", "draft": draft})
    assert response.status_code == 200
    data = response.get_json()
    assert data["intent"] == "check_draft"
    assert data["result"]["pending_index_count"] == 1


@pytest.fixture
def failed_post_id(client, pg_url):
    seed_sample_posts(pg_url)
    fakes.drain(pg_url)
    response = client.post("/api/posts", json={"title": "색인에 실패할 글", "body": "본문"})
    assert response.status_code == 201
    assert Worker(pg_url, embed=embeddings.embed_texts).run_once() == "failed"
    return response.get_json()["id"]


def test_failed_post_counts_as_failed_not_pending(client, pg_url, failed_post_id):
    with closing(db.connect(pg_url)) as conn:
        assert jobs.pending_index_count(conn) == 0
        assert jobs.failed_index_count(conn) == 1

    response = client.post(f"/api/posts/{failed_post_id}/comments", json={"body": "색인 다시 시도"})
    assert response.status_code == 201
    with closing(db.connect(pg_url)) as conn:
        assert jobs.pending_index_count(conn) == 1
        assert jobs.failed_index_count(conn) == 0

    assert fakes.drain(pg_url) == 1
    with closing(db.connect(pg_url)) as conn:
        assert jobs.pending_index_count(conn) == 0
        assert jobs.failed_index_count(conn) == 0


def test_failed_with_live_job_counts_as_pending(pg_url):
    with closing(db.connect(pg_url)) as conn:
        post_id = repo.create_post(conn, "새 글", "본문", "작성자", [])
        with conn.transaction():
            conn.execute("""
                UPDATE index_jobs SET next_run_at = now() + interval '1 hour'
                WHERE post_id = %s AND status = 'pending'
            """, (post_id,))
            conn.execute("INSERT INTO index_jobs (post_id, status) VALUES (%s, 'failed')", (post_id,))
            assert jobs.index_counts(conn) == (1, 0)

            conn.execute("""
                UPDATE index_jobs SET status = 'running', locked_until = now() + interval '5 minutes'
                WHERE post_id = %s AND status = 'pending'
            """, (post_id,))
            assert jobs.index_counts(conn) == (1, 0)


def test_index_counts_edge_cases(pg_url):
    with closing(db.connect(pg_url)) as conn:
        post_id = repo.create_post(conn, "새 글", "본문", "작성자", [])
        with conn.transaction():
            conn.execute("DELETE FROM index_jobs WHERE post_id = %s", (post_id,))
            assert jobs.index_counts(conn) == (1, 0)

            conn.execute("UPDATE posts SET indexed_at = updated_at WHERE id = %s", (post_id,))
            conn.execute("INSERT INTO index_jobs (post_id, status) VALUES (%s, 'failed')", (post_id,))
            assert jobs.index_counts(conn) == (0, 0)

        repo.add_comment(conn, post_id, "독자", "색인 뒤 댓글")
        with conn.transaction():
            conn.execute("UPDATE index_jobs SET status = 'failed' WHERE post_id = %s AND status = 'pending'", (post_id,))
            assert jobs.index_counts(conn) == (0, 1)

            conn.execute("""
                INSERT INTO index_jobs (post_id, status, last_error)
                VALUES (%s, 'done', '새 작업으로 넘김: 요청 한도 초과')
            """, (post_id,))
            assert jobs.index_counts(conn) == (0, 1)


def test_ai_check_shows_failed_index_count(client, failed_post_id, monkeypatch):
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)
    monkeypatch.setattr(llm, "generate", fake_generate_factory("가짜 답변"))
    draft = {"title": "", "body": SAMPLE_POSTS[0]["body"], "tags": []}
    model = FakeToolModel(messages=iter([
        AIMessage(content="", tool_calls=[
            {"id": "dup", "name": "detect_duplicate", "args": {"body": draft["body"]}},
            {"id": "tag", "name": "suggest_tags", "args": {"body": draft["body"]}},
        ]),
        AIMessage(content="", tool_calls=[
            {"id": "detail", "name": "get_post", "args": {"post_id": SAMPLE_POSTS[0]["id"]}},
        ]),
        {"improved_title": "문맥 교환 비용이 헷갈립니다", "message": "비슷한 글이 있습니다."},
    ]))
    monkeypatch.setattr(chat_model, "make_chat_model", lambda: model)

    response = client.post("/api/agent/run", json={"request": "이 초안을 점검해줘", "mode": "check", "draft": draft})
    assert response.status_code == 200
    data = response.get_json()
    assert data["intent"] == "check_draft"
    assert data["result"]["failed_index_count"] == 1
    assert data["result"]["pending_index_count"] == 0
