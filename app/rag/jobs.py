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
    row = conn.execute("""
        SELECT count(*) AS count
        FROM posts
        WHERE indexed_at IS NULL OR updated_at > indexed_at
    """).fetchone()
    return row["count"]
