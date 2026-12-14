import multiprocessing
from collections import Counter
from concurrent.futures import Future
from contextlib import closing, contextmanager
from threading import Barrier, Event, Thread

import pytest
from google.genai.errors import ClientError
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app import db, repo
from app import posts as post_routes
from app.rag import jobs, store
from app.rag.worker import LEASE_SECONDS, Worker
from tests import fakes


pytestmark = pytest.mark.integration

TIMEOUT = 10
POLL = 0.05
COMMENT = "임베딩을 시작한 뒤 저장한 댓글"


@pytest.fixture
def empty_pg_url(empty_pg_url):
    # Preserve the isolated search_path and bound SQL waits on all scenario connections.
    options = conninfo_to_dict(empty_pg_url).get("options", "")
    return make_conninfo(empty_pg_url, options=f"{options} -cstatement_timeout={TIMEOUT}s")


@contextmanager
def _in_thread(target, *args, on_exit=None, **kwargs):
    result = Future()

    def run():
        try:
            result.set_result(target(*args, **kwargs))
        except BaseException as error:
            result.set_exception(error)

    thread = Thread(target=run, daemon=True)
    thread.start()
    try:
        yield result
    finally:
        if on_exit is not None:
            on_exit()
        thread.join(timeout=TIMEOUT)
        assert not thread.is_alive(), f"{target.__name__} did not exit within {TIMEOUT}s"


@contextmanager
def _paused_embedding(pg_url, *, embed=fakes.fake_embed, clock=None):
    entered, release = Event(), Event()

    def paused_embed(texts, task):
        entered.set()
        assert release.wait(timeout=TIMEOUT), "embedding was not released"
        return embed(texts, task)

    worker = Worker(pg_url, embed=paused_embed, clock=clock)
    with _in_thread(worker.run_once, on_exit=release.set) as result:
        assert entered.wait(timeout=TIMEOUT), "worker did not enter embedding"
        yield result


def _wait_until(condition, message):
    stop = Event()

    def poll():
        while not stop.is_set():
            if condition():
                return
            stop.wait(timeout=POLL)

    with _in_thread(poll, on_exit=stop.set) as result:
        try:
            result.result(timeout=TIMEOUT)
        except TimeoutError:
            pytest.fail(message)


def _claim_and_hang(url):
    def hang(texts, task):
        Event().wait(timeout=TIMEOUT)
        pytest.fail("child worker was not terminated during embedding")

    Worker(url, embed=hang).run_once()


def _create_post(client, title="색인 대기열"):
    response = client.post("/api/posts", json={"title": title, "body": "워커 동시성 테스트"})
    assert response.status_code == 201
    return response.get_json()["id"]


def _comment(client, post_id):
    response = client.post(f"/api/posts/{post_id}/comments", json={"body": COMMENT})
    assert response.status_code == 201


def _job_rows(pg_url):
    with db.connect(pg_url) as conn:
        return conn.execute("""
            SELECT id, post_id, status, attempts, locked_until FROM index_jobs ORDER BY id
        """).fetchall()


def _stamps(pg_url, post_id):
    with db.connect(pg_url) as conn:
        return conn.execute("SELECT indexed_at, updated_at FROM posts WHERE id = %s", (post_id,)).fetchone()


def _chunks(pg_url, post_id):
    with db.connect(pg_url) as conn:
        return conn.execute("""
            SELECT id, text, embedding::text FROM chunks WHERE post_id = %s ORDER BY chunk_index
        """, (post_id,)).fetchall()


def _pending_count(pg_url):
    with db.connect(pg_url) as conn:
        return jobs.pending_index_count(conn)


def test_two_workers_take_a_job_once(pg_url, client):
    post_id = _create_post(client)
    calls = []

    def embed(texts, task):
        calls.append(texts)
        return fakes.fake_embed(texts, task)

    with _paused_embedding(pg_url, embed=embed) as first:
        second = Worker(pg_url, embed=embed)
        assert second.run_once() == "idle"

    assert first.result(timeout=TIMEOUT) == "done"
    assert len(calls) == 1
    job, = _job_rows(pg_url)
    assert (job["post_id"], job["status"], job["attempts"]) == (post_id, "done", 1)


def test_claim_skips_row_locked_by_another_transaction(pg_url, client):
    _create_post(client)
    job, = _job_rows(pg_url)
    worker = Worker(pg_url, embed=fakes.fake_embed)

    with closing(db.connect(pg_url)) as locker:
        locker.execute("SELECT id FROM index_jobs WHERE id = %s FOR UPDATE", (job["id"],))
        with _in_thread(worker.run_once, on_exit=locker.rollback) as result:
            assert result.result(timeout=5) == "idle"

    assert worker.run_once() == "done"


def test_two_workers_drain_many_jobs_without_duplicates(pg_url):
    with closing(db.connect(pg_url)) as conn, conn.transaction():
        post_ids = {
            title: repo.create_post(conn, title, "색인할 본문", "작성자", [], commit=False)
            for title in (f"작업 {number}" for number in range(20))
        }

    first_embeds = Barrier(2)
    first_ids, second_ids = [], []

    def drain(embedded_ids):
        def embed(texts, task):
            if not embedded_ids:
                first_embeds.wait(timeout=TIMEOUT)
            text, = texts
            title = text.splitlines()[0].removeprefix("제목: ")
            embedded_ids.append(post_ids[title])
            return fakes.fake_embed(texts, task)

        return fakes.drain(pg_url, embed=embed)

    with _in_thread(drain, first_ids) as first, _in_thread(drain, second_ids) as second:
        assert first.result(timeout=TIMEOUT) + second.result(timeout=TIMEOUT) == len(post_ids)

    assert Counter(first_ids + second_ids) == Counter(post_ids.values())
    assert {(job["post_id"], job["status"], job["attempts"]) for job in _job_rows(pg_url)} == {
        (post_id, "done", 1) for post_id in post_ids.values()
    }


def test_web_write_succeeds_while_worker_applies(pg_url, app, monkeypatch):
    client = app.test_client()
    target = _create_post(client, "워커가 반영 중인 글")
    in_apply, release, same_post_request = Event(), Event(), Event()
    replace = store.replace_post_chunks
    add_comment = post_routes.add_comment

    def pause_after_replace(conn, post_id, rows, model):
        replace(conn, post_id, rows, model)
        in_apply.set()
        assert release.wait(timeout=TIMEOUT), "apply transaction was not released"

    def signal_comment(conn, post_id, *args, **kwargs):
        if post_id == target:
            same_post_request.set()
        return add_comment(conn, post_id, *args, **kwargs)

    monkeypatch.setattr(store, "replace_post_chunks", pause_after_replace)
    monkeypatch.setattr(post_routes, "add_comment", signal_comment)

    def write_other_post():
        other_client = app.test_client()
        other_post = _create_post(other_client, "반영 대상과 다른 글")
        _comment(other_client, other_post)

    worker = Worker(pg_url, embed=fakes.fake_embed)
    with _in_thread(worker.run_once, on_exit=release.set) as result:
        assert in_apply.wait(timeout=TIMEOUT), "worker did not reach the apply transaction"
        with _in_thread(write_other_post, on_exit=release.set) as other_write:
            # Keep the apply transaction open until both unrelated writes return 201.
            other_write.result(timeout=2)
            with _in_thread(_comment, client, target, on_exit=release.set) as same_write:
                assert same_post_request.wait(timeout=TIMEOUT), "same-post request did not reach the write"
                release.set()
                same_write.result(timeout=TIMEOUT)

    assert result.result(timeout=TIMEOUT) == "done"


def test_comment_during_embedding_is_reindexed(pg_url, client):
    post_id = _create_post(client)
    original_stamp = _stamps(pg_url, post_id)["updated_at"]

    with _paused_embedding(pg_url) as first:
        _comment(client, post_id)

    assert first.result(timeout=TIMEOUT) == "done"
    stamps = _stamps(pg_url, post_id)
    assert stamps["indexed_at"] == original_stamp < stamps["updated_at"]
    assert _pending_count(pg_url) == 1
    assert [(job["post_id"], job["status"]) for job in _job_rows(pg_url)] == [
        (post_id, "done"), (post_id, "pending"),
    ]

    assert Worker(pg_url, embed=fakes.fake_embed).run_once() == "done"
    stamps = _stamps(pg_url, post_id)
    assert stamps["indexed_at"] == stamps["updated_at"]
    assert _pending_count(pg_url) == 0
    assert any(COMMENT in chunk["text"] for chunk in _chunks(pg_url, post_id))


def test_retry_and_yield_then_failure_counts_as_failed(pg_url, client):
    post_id = _create_post(client)
    entered, release = Event(), Event()

    def rate_limited(texts, task):
        raise ClientError(429, {"error": {"code": 429, "message": "quota"}})

    def pause_then_rate_limit(texts, task):
        entered.set()
        assert release.wait(timeout=TIMEOUT), "first worker was not released"
        return rate_limited(texts, task)

    worker = Worker(pg_url, embed=pause_then_rate_limit)
    with _in_thread(worker.run_once, on_exit=release.set) as first:
        assert entered.wait(timeout=TIMEOUT), "first worker did not enter embedding"
        _comment(client, post_id)
        with _paused_embedding(pg_url, embed=rate_limited) as second:
            release.set()
            assert first.result(timeout=TIMEOUT) == "retry"
        assert second.result(timeout=TIMEOUT) == "yielded"

    with db.connect(pg_url) as conn:
        retry_at = conn.execute("""
            SELECT next_run_at FROM index_jobs WHERE post_id = %s AND status = 'pending'
        """, (post_id,)).fetchone()["next_run_at"]

    def invalid_request(texts, task):
        raise ClientError(400, {"error": {"code": 400, "message": "invalid request"}})

    clock = fakes.FakeClock(start=retry_at)
    assert Worker(pg_url, embed=invalid_request, clock=clock).run_once() == "failed"
    assert [(job["post_id"], job["status"]) for job in _job_rows(pg_url)] == [
        (post_id, "failed"), (post_id, "done"),
    ]
    with db.connect(pg_url) as conn:
        assert jobs.index_counts(conn) == (0, 1)

    _comment(client, post_id)
    with db.connect(pg_url) as conn:
        assert jobs.index_counts(conn) == (1, 0)


def test_uncommitted_comment_during_claim_is_reindexed(pg_url, client):
    post_id = _create_post(client)
    worker = Worker(pg_url, embed=fakes.fake_embed)
    assert worker.run_once() == "done"
    with db.connect(pg_url) as conn:
        jobs.enqueue(conn, post_id)

    entered = Event()

    def signal_embedding(texts, task):
        entered.set()
        return fakes.fake_embed(texts, task)

    worker = Worker(pg_url, embed=signal_embedding)
    with closing(db.connect(pg_url)) as writer:
        repo.add_comment(writer, post_id, "독자", COMMENT, commit=False)
        with _in_thread(worker.run_once, on_exit=writer.rollback) as result:
            assert entered.wait(timeout=TIMEOUT), "worker did not claim the job and enter embedding"
            writer.commit()

    assert result.result(timeout=TIMEOUT) == "done"
    stamps = _stamps(pg_url, post_id)
    assert stamps["updated_at"] > stamps["indexed_at"]
    assert [job["post_id"] for job in _job_rows(pg_url) if job["status"] == "pending"] == [post_id]

    assert worker.run_once() == "done"
    stamps = _stamps(pg_url, post_id)
    assert stamps["indexed_at"] == stamps["updated_at"]
    assert _pending_count(pg_url) == 0
    assert any(COMMENT in chunk["text"] for chunk in _chunks(pg_url, post_id))


def test_jobs_pile_up_without_worker_and_catch_up(pg_url, client):
    post_ids = [_create_post(client, f"밀린 글 {number}") for number in range(3)]
    for post_id in post_ids[:2]:
        _comment(client, post_id)

    assert [(job["post_id"], job["status"]) for job in _job_rows(pg_url)] == [
        (post_id, "pending") for post_id in post_ids
    ]
    assert _pending_count(pg_url) == 3

    stop = Event()
    worker = Worker(pg_url, embed=fakes.fake_embed, sleep=stop.wait)
    with _in_thread(worker.run_forever, stop, poll=POLL, on_exit=stop.set) as result:
        _wait_until(lambda: _pending_count(pg_url) == 0, "worker did not catch up within 10s")

    result.result(timeout=TIMEOUT)
    assert [(job["post_id"], job["status"]) for job in _job_rows(pg_url)] == [
        (post_id, "done") for post_id in post_ids
    ]


def test_lease_expires_after_worker_dies(pg_url, client):
    post_id = _create_post(client)
    process = multiprocessing.get_context("spawn").Process(target=_claim_and_hang, args=(pg_url,))
    process.start()
    try:
        _wait_until(lambda: _job_rows(pg_url)[0]["status"] == "running", "child did not claim the job within 10s")
        assert process.is_alive(), "child exited before termination"
        lease, = _job_rows(pg_url)
        assert lease["attempts"] == 1 and lease["locked_until"] is not None
    finally:
        if process.is_alive():
            process.terminate()
        process.join(timeout=TIMEOUT)
        terminated = not process.is_alive()
        if not terminated:
            process.kill()
            process.join(timeout=TIMEOUT)
            assert not process.is_alive(), "child worker did not exit after kill()"
        process.close()
        assert terminated, "child worker did not exit after terminate()"

    assert _job_rows(pg_url) == [lease]
    clock = fakes.FakeClock()
    worker = Worker(pg_url, embed=fakes.fake_embed, clock=clock)
    assert worker.run_once() == "idle"
    clock.advance(LEASE_SECONDS + 1)
    assert worker.run_once() == "done"
    job, = _job_rows(pg_url)
    assert (job["id"], job["status"], job["attempts"], job["locked_until"]) == (lease["id"], "done", 2, None)
    assert _chunks(pg_url, post_id)


def test_late_worker_cannot_apply_after_lease_lost(pg_url, client):
    post_id = _create_post(client)
    clock = fakes.FakeClock()

    with _paused_embedding(pg_url, clock=clock) as first:
        clock.advance(LEASE_SECONDS + 1)
        second = Worker(pg_url, embed=fakes.hash_embed, clock=clock)
        assert second.run_once() == "done"
        recovered_chunks = _chunks(pg_url, post_id)
        assert recovered_chunks

    assert first.result(timeout=TIMEOUT) == "lost"
    assert _chunks(pg_url, post_id) == recovered_chunks
    job, = _job_rows(pg_url)
    assert (job["status"], job["attempts"], job["locked_until"]) == ("done", 2, None)
