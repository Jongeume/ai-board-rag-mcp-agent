import re
import subprocess
import sys
from contextlib import closing
from datetime import date
from urllib.parse import urlsplit

import pytest

import app.seed as seed_mod
from app.db import REPO_ROOT, connect
from app.repo import create_post, get_post, list_posts
from app.seed import SeedError, seed_database


TODAY = date(2026, 12, 11)
SEED_FILE = str(REPO_ROOT / "seed" / "posts.json")
ISO_SECONDS = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")


def _posts(url):
    with closing(connect(url)) as conn:
        return list_posts(conn)


def test_seed_meets_content_rules(pg_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    n = seed_database(pg_url, SEED_FILE, TODAY)
    assert n >= 30
    with closing(connect(pg_url)) as conn:
        posts = [get_post(conn, p["id"]) for p in list_posts(conn)]
    assert all(2 <= len(p["tags"]) <= 4 for p in posts)
    assert all(len(p["comments"]) <= 4 for p in posts)
    assert sum("문맥 교환" in p["body"] for p in posts) >= 2
    assert any("논쟁" in p["tags"] for p in posts)
    assert sum(len(p["body"]) > 500 for p in posts) >= 3
    assert all(ISO_SECONDS.fullmatch(p["created_at"]) for p in posts)
    assert all("2026-11-21" <= p["created_at"][:10] <= "2026-12-10" for p in posts)
    assert sum(p["created_at"][:10] >= "2026-12-05" for p in posts) >= 5


def test_comment_time_follows_post(pg_url):
    seed_database(pg_url, SEED_FILE, TODAY)
    with closing(connect(pg_url)) as conn:
        for p in (get_post(conn, x["id"]) for x in list_posts(conn)):
            assert all(ISO_SECONDS.fullmatch(c["created_at"]) for c in p["comments"])
            assert all(c["created_at"] > p["created_at"] for c in p["comments"])
            assert all(c["created_at"] < "2026-12-11T00:00:00" for c in p["comments"])


def test_seed_is_repeatable_with_reset(pg_url):
    seed_database(pg_url, SEED_FILE, TODAY)
    first = _posts(pg_url)
    seed_database(pg_url, SEED_FILE, TODAY, reset=True)
    assert _posts(pg_url) == first


def test_seed_refuses_existing_posts_without_reset(pg_url):
    seed_database(pg_url, SEED_FILE, TODAY)
    with closing(connect(pg_url)) as conn:
        create_post(conn, "내 글", "본문", "me", [])
        before = list_posts(conn)
    with pytest.raises(SeedError) as e:
        seed_database(pg_url, SEED_FILE, TODAY)
    assert str(e.value) == "이미 게시글이 있습니다. 지우고 다시 넣으려면 --reset 을 붙이세요"
    assert _posts(pg_url) == before


def test_broken_seed_file_keeps_old_data(pg_url, tmp_path):
    seed_database(pg_url, SEED_FILE, TODAY)
    before = _posts(pg_url)
    bad = tmp_path / "bad.json"
    for content in ('[{"title": "제목만"}]',
                    '[{"title":"t","body":"b","author":"a","tags":["x","y"],"days_ago":0,"time":"09:00","comments":[]}]'):
        bad.write_text(content, encoding="utf-8")
        with pytest.raises(SeedError):
            seed_database(pg_url, str(bad), TODAY, reset=True)
        assert _posts(pg_url) == before


def test_failure_during_load_rolls_back(pg_url, monkeypatch):
    seed_database(pg_url, SEED_FILE, TODAY)
    before = _posts(pg_url)

    def boom(*a, **k):
        raise RuntimeError("적재 중 실패")

    monkeypatch.setattr(seed_mod, "add_comment", boom)
    with pytest.raises(RuntimeError):
        seed_database(pg_url, SEED_FILE, TODAY, reset=True)
    assert _posts(pg_url) == before


def run_script(*args):
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "seed.py"), *args],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8",
    )


def test_seed_script_runs_from_repo_root(pg_url):
    assert run_script("--help").returncode == 0
    first = run_script("--db", pg_url, "--today", "2026-12-11")
    assert first.returncode == 0, (first.stdout, first.stderr)
    assert "대상 DB: " in first.stdout and "게시글" in first.stdout
    if urlsplit(pg_url).password is not None:
        assert "***@" in first.stdout
        assert pg_url not in first.stdout
    second = run_script("--db", pg_url, "--today", "2026-12-11")
    assert second.returncode == 1 and "--reset" in second.stdout


@pytest.mark.integration
def test_seed_script_reports_unreachable_db():
    url = "postgresql://board:board@127.0.0.1:1/x"
    result = run_script("--db", url)

    assert result.returncode == 1
    assert len(result.stdout.splitlines()) == 1
    assert "Traceback" not in result.stdout + result.stderr
    assert url not in result.stdout + result.stderr
