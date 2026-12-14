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
        SELECT count(*) FILTER (WHERE latest.status IS DISTINCT FROM 'failed') AS pending,
               count(*) FILTER (WHERE latest.status = 'failed') AS failed
        FROM posts AS p
        LEFT JOIN (
            SELECT DISTINCT ON (post_id) post_id, status
            FROM index_jobs
            ORDER BY post_id, id DESC
        ) AS latest ON latest.post_id = p.id
        WHERE p.indexed_at IS NULL OR p.updated_at > p.indexed_at
    """).fetchone()
    return row["pending"], row["failed"]
