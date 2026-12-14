from psycopg import Connection


def enqueue(conn: Connection, post_id: int) -> None:
    conn.execute("""
        INSERT INTO index_jobs (post_id) VALUES (%s)
        ON CONFLICT (post_id) WHERE status = 'pending' DO NOTHING
    """, (post_id,))


def enqueue_all(conn: Connection) -> int:
    return conn.execute("""
        INSERT INTO index_jobs (post_id)
        SELECT id FROM posts
        ON CONFLICT (post_id) WHERE status = 'pending' DO NOTHING
    """).rowcount


def pending_index_count(conn: Connection) -> int:
    pending, _ = index_counts(conn)
    return pending


def failed_index_count(conn: Connection) -> int:
    _, failed = index_counts(conn)
    return failed


def index_counts(conn: Connection) -> tuple[int, int]:
    row = conn.execute("""
        WITH stale_posts AS (
            SELECT EXISTS (
                SELECT 1 FROM index_jobs AS failed_job
                WHERE failed_job.post_id = p.id AND failed_job.status = 'failed'
            ) AND NOT EXISTS (
                SELECT 1 FROM index_jobs AS live
                WHERE live.post_id = p.id AND live.status IN ('pending', 'running')
            ) AS failed
            FROM posts AS p
            WHERE p.indexed_at IS NULL OR p.updated_at > p.indexed_at
        )
        SELECT count(*) FILTER (WHERE NOT failed) AS pending,
               count(*) FILTER (WHERE failed) AS failed
        FROM stale_posts
    """).fetchone()
    return row["pending"], row["failed"]
