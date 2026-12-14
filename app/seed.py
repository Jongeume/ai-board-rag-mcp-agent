import json
import re
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path

from app.db import connect, init_db
from app.repo import create_post, add_comment


class SeedError(Exception):
    pass


def load_seed_file(seed_path: str) -> list[dict]:
    try:
        posts = json.loads(Path(seed_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise SeedError(f"seed 파일을 읽을 수 없습니다: {error}") from error

    if not isinstance(posts, list):
        raise SeedError("seed 파일에는 게시글 배열이 필요합니다")

    for number, post in enumerate(posts, start=1):
        if not isinstance(post, dict) or not all(
            isinstance(post.get(field), str) for field in ("title", "body", "author")
        ):
            raise SeedError(f"게시글 {number}의 제목, 본문, 작성자는 문자열이어야 합니다")

        tags = post.get("tags")
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise SeedError(f"게시글 {number}의 태그는 문자열 배열이어야 합니다")

        days_ago = post.get("days_ago")
        if type(days_ago) is not int or not 1 <= days_ago <= 20:
            raise SeedError(f"게시글 {number}의 days_ago는 1~20 사이 정수여야 합니다")

        clock = post.get("time")
        if not isinstance(clock, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock):
            raise SeedError(f"게시글 {number}의 time은 HH:MM 형식이어야 합니다")

        comments = post.get("comments")
        if not isinstance(comments, list):
            raise SeedError(f"게시글 {number}의 댓글은 배열이어야 합니다")

        hours, minutes = map(int, clock.split(":"))
        minutes_until_midnight = 24 * 60 - (hours * 60 + minutes)
        for comment in comments:
            if not isinstance(comment, dict) or not all(
                isinstance(comment.get(field), str) for field in ("author", "body")
            ):
                raise SeedError(f"게시글 {number}의 댓글 작성자와 본문은 문자열이어야 합니다")

            minutes_after = comment.get("minutes_after")
            if type(minutes_after) is not int or not 1 <= minutes_after < minutes_until_midnight:
                raise SeedError(f"게시글 {number}의 댓글 시각은 같은 날의 글 작성 시각보다 뒤여야 합니다")

    return posts


def seed_database(db_path: str, seed_path: str, today: date, reset: bool = False) -> int:
    posts = load_seed_file(seed_path)
    with closing(connect(db_path)) as conn, conn:
        # Lock writers before checking for existing posts and include DDL in the transaction.
        conn.execute("BEGIN IMMEDIATE")
        has_posts_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'posts'"
        ).fetchone()
        if not reset and has_posts_table and conn.execute("SELECT 1 FROM posts LIMIT 1").fetchone():
            raise SeedError("이미 게시글이 있습니다. 지우고 다시 넣으려면 --reset 을 붙이세요")

        init_db(db_path, conn)
        for post in posts:
            post_date = today - timedelta(days=post["days_ago"])
            created_at = datetime.combine(post_date, time.fromisoformat(post["time"]))
            post_id = create_post(
                conn, post["title"], post["body"], post["author"], post["tags"],
                created_at=created_at.isoformat(timespec="seconds"), commit=False,
            )
            for comment in post["comments"]:
                comment_date = created_at + timedelta(minutes=comment["minutes_after"])
                add_comment(
                    conn, post_id, comment["author"], comment["body"],
                    created_at=comment_date.isoformat(timespec="seconds"), commit=False,
                )

    return len(posts)
