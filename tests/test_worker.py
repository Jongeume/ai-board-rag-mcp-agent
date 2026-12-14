import subprocess
import sys
from contextlib import closing
from datetime import timedelta
from threading import Event
from unittest.mock import MagicMock, Mock

import psycopg
import pytest
from google.genai.errors import ClientError, ServerError
from langchain_core.messages import AIMessage

from app import db, llm, repo
from app.agent import chat_model
from app.rag import embeddings, jobs, store
from app.rag.documents import build_chunks
from scripts import build_index as build_index_script
from tests import fakes


TITLE = "프로세스 문맥 교환 비용"
BODY = "프로세스 문맥 교환 때 주소 공간이 바뀌며 캐시와 주소 변환 비용이 발생한다. 스레드 교환과 차이를 정리했다."


@pytest.mark.integration
@pytest.mark.parametrize("mode", ["--drain", "--once"])
def test_worker_script_reports_unreachable_db(mode):
    url = "postgresql://board:board@127.0.0.1:1/x"
    result = subprocess.run(
        [sys.executable, "scripts/worker.py", "--db", url, mode],
        cwd=db.REPO_ROOT, capture_output=True, encoding="utf-8", timeout=20,
    )

    assert result.returncode == 1
    assert "postgresql://board:***@127.0.0.1:1/x" in result.stdout
    assert len(result.stdout.splitlines()) == 2
    assert "Traceback" not in result.stdout + result.stderr


def test_run_forever_resumes_after_db_error(monkeypatch):
    from app.rag.worker import Worker

    stop = Event()
    outcomes = iter([psycopg.OperationalError("연결 끊김\n상세 정보"), "done", "idle"])
    waits, logs = [], []

    def run_once():
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            stop.set()

    worker = Worker("unused", sleep=sleep, log=logs.append)
    monkeypatch.setattr(worker, "run_once", run_once)
    worker.run_forever(stop)

    assert logs == ["DB 오류: 연결 끊김"]
    assert waits == [1.0, 1.0]


def test_run_forever_survives_unexpected_error(monkeypatch):
    from app.rag.worker import Worker

    stop = Event()
    waits, logs = [], []
    outcomes = iter([RuntimeError("뜻밖"), "idle"])

    def run_once():
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        stop.set()
        return outcome

    worker = Worker("unused", sleep=waits.append, log=logs.append)
    monkeypatch.setattr(worker, "run_once", run_once)
    worker.run_forever(stop, poll=0.25)

    assert logs == ["작업 처리 오류: RuntimeError: 뜻밖"]
    assert waits == [0.25, 0.25]


def test_run_forever_propagates_keyboard_interrupt(monkeypatch):
    from app.rag.worker import Worker

    sleep = Mock(side_effect=AssertionError("종료 요청 뒤에는 대기하지 않는다"))
    log = Mock()
    worker = Worker("unused", sleep=sleep, log=log)
    monkeypatch.setattr(worker, "run_once", Mock(side_effect=KeyboardInterrupt))

    with pytest.raises(KeyboardInterrupt):
        worker.run_forever()

    sleep.assert_not_called()
    log.assert_not_called()


@pytest.fixture
def post_id(client):
    response = client.post("/api/posts", json={"title": TITLE, "body": BODY})
    assert response.status_code == 201
    return response.get_json()["id"]


@pytest.fixture
def make_worker(pg_url):
    from app.rag.worker import Worker

    def make(embed=fakes.fake_embed, clock=None):
        if clock is None:
            clock = fakes.FakeClock()
        return Worker(pg_url, embed=embed, clock=clock, rand=lambda: 0.0, log=lambda *_: None)

    return make


def _chunks(url, post_id):
    with closing(db.connect(url)) as conn:
        return conn.execute(
            "SELECT id, text, embed_model FROM chunks WHERE post_id = %s ORDER BY chunk_index", (post_id,)
        ).fetchall()


def _stamps(url, post_id):
    with closing(db.connect(url)) as conn:
        return conn.execute("SELECT indexed_at, updated_at FROM posts WHERE id = %s", (post_id,)).fetchone()


def _jobs(url, post_id):
    with closing(db.connect(url)) as conn:
        return conn.execute("""
            SELECT status, attempts, next_run_at, last_error, locked_until
            FROM index_jobs WHERE post_id = %s ORDER BY id
        """, (post_id,)).fetchall()


def _comment(client, post_id):
    response = client.post(f"/api/posts/{post_id}/comments", json={"body": "쿼카코알라"})
    assert response.status_code == 201


def _raise_rate_limit(retry_delay=None):
    details = []
    if retry_delay is not None:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay})
    cause = ClientError(429, {"error": {"code": 429, "message": "quota", "details": details}})
    raise llm.LLMError("Gemini 호출 한도 초과") from cause


def test_saved_post_is_indexed_by_one_worker_run(pg_url, post_id, make_worker):
    worker = make_worker(embed=fakes.hash_embed)
    assert worker.run_once() == "done"

    with closing(db.connect(pg_url)) as conn:
        post = repo.get_post(conn, post_id)
    chunks = _chunks(pg_url, post_id)
    assert len(chunks) == len(build_chunks([post]))
    assert {chunk["embed_model"] for chunk in chunks} == {"gemini-embedding-001"}
    stamps = _stamps(pg_url, post_id)
    assert stamps["indexed_at"] == stamps["updated_at"]
    job, = _jobs(pg_url, post_id)
    assert job["status"] == "done"
    assert job["attempts"] == 1
    assert job["locked_until"] is None
    query = fakes.hash_embed([TITLE + "\n" + BODY], "query")[0]
    assert store.search(pg_url, query)[0]["post_id"] == post_id
    assert worker.run_once() == "idle"


def test_ai_check_finds_freshly_indexed_post_as_duplicate(pg_url, client, monkeypatch):
    fakes.seed_sample_posts(pg_url)
    fakes.drain(pg_url, embed=fakes.hash_embed)
    response = client.post("/api/posts", json={"title": TITLE, "body": BODY})
    assert response.status_code == 201
    post_id = response.get_json()["id"]
    fakes.drain(pg_url, embed=fakes.hash_embed)

    monkeypatch.setattr(embeddings, "embed_texts", fakes.hash_embed)
    monkeypatch.setattr(llm, "generate", fakes.fake_generate_factory("가짜 답변"))
    fields = {"title": TITLE, "body": BODY}
    draft = {**fields, "tags": []}
    model = fakes.FakeToolModel(messages=iter([
        AIMessage(content="", tool_calls=[
            {"id": "dup", "name": "detect_duplicate", "args": fields},
            {"id": "tag", "name": "suggest_tags", "args": fields},
        ]),
        AIMessage(content="", tool_calls=[
            {"id": "detail", "name": "get_post", "args": {"post_id": post_id}},
        ]),
        {"improved_title": TITLE, "message": "비슷한 글이 있습니다."},
    ]))
    monkeypatch.setattr(chat_model, "make_chat_model", lambda: model)

    response = client.post("/api/agent/run", json={"request": "이 초안을 점검해줘", "mode": "check", "draft": draft})
    assert response.status_code == 200
    data = response.get_json()
    assert data["intent"] == "check_draft"
    result = data["result"]
    assert result["duplicate"]["level"] == "high"
    assert result["related_posts"][0]["post_id"] == post_id
    assert result["pending_index_count"] == 0


def test_comment_replaces_chunks(pg_url, client, post_id, make_worker):
    assert make_worker().run_once() == "done"
    before = _chunks(pg_url, post_id)

    _comment(client, post_id)
    with closing(db.connect(pg_url)) as conn:
        assert jobs.pending_index_count(conn) == 1
    assert make_worker().run_once() == "done"

    after = _chunks(pg_url, post_id)
    assert any("쿼카코알라" in row["text"] for row in after)
    assert {row["id"] for row in before}.isdisjoint(row["id"] for row in after)
    stamps = _stamps(pg_url, post_id)
    assert stamps["indexed_at"] == stamps["updated_at"]


def test_retries_429_twice_then_succeeds(pg_url, post_id, make_worker):
    clock = fakes.FakeClock()
    calls = 0

    def embed(texts, task):
        nonlocal calls
        calls += 1
        if calls <= 2:
            _raise_rate_limit()
        return fakes.fake_embed(texts, task)

    worker = make_worker(embed=embed, clock=clock)
    for attempts, delay in enumerate((2, 4), start=1):
        assert worker.run_once() == "retry"
        job, = _jobs(pg_url, post_id)
        assert job["status"] == "pending"
        assert job["attempts"] == attempts
        assert job["next_run_at"] == clock() + timedelta(seconds=delay)
        assert job["last_error"]
        assert worker.run_once() == "idle"
        clock.advance(delay)

    assert worker.run_once() == "done"
    job, = _jobs(pg_url, post_id)
    assert job["attempts"] == 3
    assert _chunks(pg_url, post_id)


def test_server_retry_delay_wins(pg_url, post_id, make_worker):
    clock = fakes.FakeClock()

    def embed(texts, task):
        _raise_rate_limit("17s")

    assert make_worker(embed=embed, clock=clock).run_once() == "retry"
    job, = _jobs(pg_url, post_id)
    assert job["next_run_at"] == clock() + timedelta(seconds=17)


def test_server_delay_over_lease_reschedules_without_sleep(pg_url, post_id):
    from app.rag.worker import Worker

    clock = fakes.FakeClock()
    sleeps = []

    def embed(texts, task):
        _raise_rate_limit("3600s")

    worker = Worker(pg_url, embed=embed, clock=clock, sleep=sleeps.append)
    assert worker.run_once() == "retry"
    job, = _jobs(pg_url, post_id)
    assert job["next_run_at"] == clock() + timedelta(seconds=300)
    assert job["locked_until"] is None
    assert job["status"] == "pending"
    assert sleeps == []


def test_gives_up_after_five_retries(pg_url, post_id, make_worker):
    clock = fakes.FakeClock()

    def embed(texts, task):
        raise ServerError(503, {"error": {"code": 503, "message": "unavailable"}})

    worker = make_worker(embed=embed, clock=clock)
    for delay in (2, 4, 8, 16, 32):
        assert worker.run_once() == "retry"
        job, = _jobs(pg_url, post_id)
        assert job["next_run_at"] == clock() + timedelta(seconds=delay)
        clock.advance(delay)

    assert worker.run_once() == "failed"
    job, = _jobs(pg_url, post_id)
    assert job["attempts"] == 6
    assert job["status"] == "failed"
    assert "503" in job["last_error"]
    assert not _chunks(pg_url, post_id)
    clock.advance(3600)
    assert worker.run_once() == "idle"


def test_missing_key_fails_without_retry(pg_url, post_id, make_worker):
    assert make_worker(embed=embeddings.embed_texts).run_once() == "failed"
    job, = _jobs(pg_url, post_id)
    assert job["attempts"] == 1
    assert job["status"] == "failed"
    assert "GEMINI_API_KEY" in job["last_error"]


def test_failure_while_replacing_keeps_previous_chunks(pg_url, client, post_id, make_worker, monkeypatch):
    assert make_worker().run_once() == "done"
    before = _chunks(pg_url, post_id)
    indexed_at = _stamps(pg_url, post_id)["indexed_at"]
    _comment(client, post_id)

    def fail_replacement(conn, post_id, rows, model):
        conn.execute("DELETE FROM chunks WHERE post_id = %s", (post_id,))
        raise psycopg.errors.DiskFull("디스크 공간 부족")

    monkeypatch.setattr(store, "replace_post_chunks", fail_replacement)
    assert make_worker().run_once() == "retry"
    assert _chunks(pg_url, post_id) == before
    assert _stamps(pg_url, post_id)["indexed_at"] == indexed_at
    assert _jobs(pg_url, post_id)[-1]["status"] == "pending"


def test_stale_result_does_not_overwrite_newer_index(pg_url, client, post_id, make_worker):
    before = _stamps(pg_url, post_id)["updated_at"]
    newer_chunks = []

    def embed(texts, task):
        _comment(client, post_id)
        assert make_worker().run_once() == "done"
        newer_chunks.extend(_chunks(pg_url, post_id))
        return fakes.fake_embed(texts, task)

    assert make_worker(embed=embed).run_once() == "stale"
    assert _chunks(pg_url, post_id) == newer_chunks
    assert any("쿼카코알라" in row["text"] for row in newer_chunks)
    stamps = _stamps(pg_url, post_id)
    assert stamps["indexed_at"] == stamps["updated_at"] > before
    assert [job["status"] for job in _jobs(pg_url, post_id)] == ["done", "done"]


def test_retry_yields_to_newer_pending_job(pg_url, client, post_id, make_worker):
    def embed(texts, task):
        _comment(client, post_id)
        _raise_rate_limit()

    assert make_worker(embed=embed).run_once() == "yielded"
    older, newer = _jobs(pg_url, post_id)
    assert older["status"] == "done"
    assert older["last_error"].startswith("새 작업으로 넘김: ")
    assert newer["status"] == "pending"


def test_build_index_script_enqueues_all_posts(pg_url, capsys):
    fakes.seed_sample_posts(pg_url)
    with closing(db.connect(pg_url)) as conn, conn.transaction():
        conn.execute("UPDATE index_jobs SET status = 'done'")

    assert build_index_script.main(["--db", pg_url]) == 0
    assert "색인 작업 5개 등록" in capsys.readouterr().out
    with closing(db.connect(pg_url)) as conn:
        pending = conn.execute("SELECT count(*) AS n FROM index_jobs WHERE status = 'pending'").fetchone()["n"]
        assert pending == conn.execute("SELECT count(*) AS n FROM posts").fetchone()["n"]

    assert build_index_script.main(["--db", pg_url]) == 0
    assert "색인 작업 0개 등록" in capsys.readouterr().out


def test_build_index_reports_failed_before_requeue(pg_url, post_id, capsys):
    with closing(db.connect(pg_url)) as conn, conn.transaction():
        conn.execute("UPDATE index_jobs SET status = 'failed' WHERE post_id = %s", (post_id,))
        assert jobs.index_counts(conn) == (0, 1)

    assert build_index_script.main(["--db", pg_url]) == 0
    assert "색인 대기 1개, 다시 등록한 색인 실패 1개" in capsys.readouterr().out
    with closing(db.connect(pg_url)) as conn:
        assert jobs.index_counts(conn) == (1, 0)


def test_build_index_output_uses_counts_on_both_sides_of_enqueue(monkeypatch, capsys):
    connection = MagicMock()
    conn = connection.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = {"count": 1}
    enqueue_all = Mock(return_value=1)

    def index_counts(_conn):
        return (1, 0) if enqueue_all.called else (0, 1)

    monkeypatch.setattr(db, "connect", lambda _url: connection)
    monkeypatch.setattr(store, "indexed_models", lambda _url: [])
    monkeypatch.setattr(jobs, "enqueue_all", enqueue_all)
    monkeypatch.setattr(jobs, "index_counts", index_counts)

    assert build_index_script.main(["--db", "unused"]) == 0
    assert capsys.readouterr().out == (
        "색인 작업 1개 등록 (게시글 1개, 색인 대기 1개, 다시 등록한 색인 실패 1개). "
        "scripts/worker.py 로 처리하세요\n"
    )
