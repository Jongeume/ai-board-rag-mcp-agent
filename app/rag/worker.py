import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Event

import psycopg
from pgvector import Vector

from app import db, repo
from app.rag import documents, embeddings, jobs, retry, store


LEASE_SECONDS = 300
POLL_SECONDS = 1.0


@dataclass(frozen=True)
class _Lease:
    id: int
    post_id: int
    attempts: int
    locked_until: datetime

    def lock(self, conn: psycopg.Connection) -> bool:
        return conn.execute("""
            SELECT id FROM index_jobs
            WHERE id = %s AND status = 'running' AND locked_until = %s
            FOR UPDATE
        """, (self.id, self.locked_until)).fetchone() is not None

    def finish(self, conn: psycopg.Connection, status: str = "done", message: str | None = None) -> None:
        conn.execute("""
            UPDATE index_jobs SET status = %s, locked_until = NULL, last_error = %s
            WHERE id = %s
        """, (status, message, self.id))


class Worker:
    def __init__(self, url: str, embed=None, clock=None, rand=None, sleep=time.sleep, log=print):
        self.url = url
        self.embed = embeddings.embed_texts if embed is None else embed
        self.clock = _utc_now if clock is None else clock
        self.rand = random.random if rand is None else rand
        self.sleep = sleep
        self.log = log

    def _claim(self) -> _Lease | None:
        with db.connect(self.url) as conn:
            now = self.clock()
            job = conn.execute("""
                SELECT id, post_id, attempts FROM index_jobs
                WHERE (status = 'pending' AND next_run_at <= %(now)s)
                   OR (status = 'running' AND locked_until < %(now)s)
                ORDER BY next_run_at, id
                LIMIT 1 FOR UPDATE SKIP LOCKED
            """, {"now": now}).fetchone()
            if job is None:
                return None
            lease = _Lease(job["id"], job["post_id"], job["attempts"] + 1, now + timedelta(seconds=LEASE_SECONDS))
            conn.execute("""
                UPDATE index_jobs SET status = 'running', locked_until = %s, attempts = %s
                WHERE id = %s
            """, (lease.locked_until, lease.attempts, lease.id))
            return lease

    def _read_post(self, post_id: int) -> tuple[dict, datetime] | None:
        with db.connect(self.url) as conn:
            # Use the same snapshot for the version, post and its comments.
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            post = repo.get_post(conn, post_id)
            if post is None:
                return None
            row = conn.execute("SELECT updated_at FROM posts WHERE id = %s", (post_id,)).fetchone()
            return post, row["updated_at"]

    def _apply(
        self, lease: _Lease, updated_at: datetime | None, rows: list[tuple[int, int, str, Vector]]
    ) -> str:
        with db.connect(self.url) as conn:
            if not lease.lock(conn):
                conn.rollback()
                return "lost"
            if updated_at is None:
                lease.finish(conn)
                return "done"

            post = conn.execute("""
                UPDATE posts SET indexed_at = %(updated_at)s
                WHERE id = %(post_id)s AND (indexed_at IS NULL OR indexed_at <= %(updated_at)s)
                RETURNING id
            """, {"updated_at": updated_at, "post_id": lease.post_id}).fetchone()
            if post is not None:
                store.replace_post_chunks(conn, lease.post_id, rows, store.current_embed_model())
            lease.finish(conn)

            # Read after concurrent comment updates, even if the guarded UPDATE matched no row.
            pending = conn.execute("""
                SELECT updated_at > indexed_at OR indexed_at IS NULL AS needs_index
                FROM posts WHERE id = %s FOR NO KEY UPDATE
            """, (lease.post_id,)).fetchone()
            if pending is not None and pending["needs_index"]:
                jobs.enqueue(conn, lease.post_id)
            return "stale" if post is None else "done"

    def _record_failure(self, lease: _Lease, failure: retry.Failure, wait: float | None) -> str:
        with db.connect(self.url) as conn:
            if not lease.lock(conn):
                return "lost"
            if wait is None:
                lease.finish(conn, "failed", failure.message)
                return "failed"

            pending = conn.execute("""
                SELECT id FROM index_jobs WHERE post_id = %s AND status = 'pending'
            """, (lease.post_id,)).fetchone()
            if pending is None:
                try:
                    # Cover an enqueue racing the check without aborting the outer transaction.
                    with conn.transaction():
                        conn.execute("""
                            UPDATE index_jobs
                            SET status = 'pending', next_run_at = %s, locked_until = NULL, last_error = %s
                            WHERE id = %s
                        """, (self.clock() + timedelta(seconds=wait), failure.message, lease.id))
                except psycopg.errors.UniqueViolation as error:
                    if error.diag.constraint_name != "index_jobs_one_pending":
                        raise
                else:
                    return "retry"

            lease.finish(conn, message=f"새 작업으로 넘김: {failure.message}")
            return "yielded"

    def run_once(self) -> str:
        lease = self._claim()
        if lease is None:
            return "idle"

        message = ""
        try:
            snapshot = self._read_post(lease.post_id)
            if snapshot is None:
                result = self._apply(lease, None, [])
            else:
                post, updated_at = snapshot
                chunks = documents.build_chunks([post])
                vectors = self.embed([chunk["text"] for chunk in chunks], "document")
                result = self._apply(lease, updated_at, store.chunk_rows(chunks, vectors))
        except Exception as error:
            failure = retry.classify_error(error)
            wait = retry.next_step(failure, lease.attempts, self.rand)
            result = self._record_failure(lease, failure, wait)
            if result != "lost":
                message = f": {failure.message.splitlines()[0]}"

        self.log(f"작업 {lease.id} 글 {lease.post_id}: {result}{message}")
        return result

    def drain(self, max_runs: int = 10_000) -> int:
        for runs in range(max_runs):
            if self.run_once() == "idle":
                return runs
        return max(0, max_runs)

    def run_forever(self, stop: Event | None = None, poll: float = POLL_SECONDS) -> None:
        while stop is None or not stop.is_set():
            try:
                result = self.run_once()
            except psycopg.Error as error:
                message = str(error).partition("\n")[0]
                self.log(f"DB 오류: {message}")
            except Exception as error:
                message = str(error).partition("\n")[0]
                self.log(f"작업 처리 오류: {type(error).__name__}: {message}")
            else:
                if result != "idle":
                    continue
            self.sleep(poll)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)
