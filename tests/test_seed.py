import subprocess
import sys
from datetime import date

import pytest

import app.seed as seed_mod
from app.db import REPO_ROOT, connect
from app.repo import create_post, get_post, list_posts
from app.seed import SeedError, seed_database


pytestmark = pytest.mark.integration


TODAY = date(2026, 12, 11)
SEED_FILE = str(REPO_ROOT / "seed" / "posts.json")


def test_seed_meets_content_rules(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = str(tmp_path / "s.db")
    n = seed_database(db, SEED_FILE, TODAY)
    assert n >= 30
    conn = connect(db)
    posts = [get_post(conn, p["id"]) for p in list_posts(conn)]
    assert all(2 <= len(p["tags"]) <= 4 for p in posts)
    assert all(len(p["comments"]) <= 4 for p in posts)
    assert sum("문맥 교환" in p["body"] for p in posts) >= 2
    assert any("논쟁" in p["tags"] for p in posts)
    assert sum(len(p["body"]) > 500 for p in posts) >= 3
    assert all("2026-11-21" <= p["created_at"][:10] <= "2026-12-10" for p in posts)
    assert sum(p["created_at"][:10] >= "2026-12-05" for p in posts) >= 5


def test_comment_time_follows_post(tmp_path):
    db = str(tmp_path / "s.db")
    seed_database(db, SEED_FILE, TODAY)
    conn = connect(db)
    for p in (get_post(conn, x["id"]) for x in list_posts(conn)):
        assert all(c["created_at"] > p["created_at"] for c in p["comments"])
        assert all(c["created_at"] < "2026-12-11T00:00:00" for c in p["comments"])


def test_seed_is_repeatable_with_reset(tmp_path):
    db = str(tmp_path / "s.db")
    seed_database(db, SEED_FILE, TODAY)
    first = list_posts(connect(db))
    seed_database(db, SEED_FILE, TODAY, reset=True)
    assert list_posts(connect(db)) == first


def test_seed_refuses_existing_posts_without_reset(tmp_path):
    db = str(tmp_path / "s.db")
    seed_database(db, SEED_FILE, TODAY)
    conn = connect(db)
    create_post(conn, "내 글", "본문", "me", [])
    before = list_posts(conn)
    conn.close()
    with pytest.raises(SeedError) as e:
        seed_database(db, SEED_FILE, TODAY)
    assert str(e.value) == "이미 게시글이 있습니다. 지우고 다시 넣으려면 --reset 을 붙이세요"
    assert list_posts(connect(db)) == before


def test_broken_seed_file_keeps_old_data(tmp_path):
    db = str(tmp_path / "s.db")
    seed_database(db, SEED_FILE, TODAY)
    before = list_posts(connect(db))
    bad = tmp_path / "bad.json"
    for content in ('[{"title": "제목만"}]',
                    '[{"title":"t","body":"b","author":"a","tags":["x","y"],"days_ago":0,"time":"09:00","comments":[]}]'):
        bad.write_text(content, encoding="utf-8")
        with pytest.raises(SeedError):
            seed_database(db, str(bad), TODAY, reset=True)
        assert list_posts(connect(db)) == before


def test_failure_during_load_rolls_back(tmp_path, monkeypatch):
    db = str(tmp_path / "s.db")
    seed_database(db, SEED_FILE, TODAY)
    before = list_posts(connect(db))

    def boom(*a, **k):
        raise RuntimeError("적재 중 실패")

    monkeypatch.setattr(seed_mod, "add_comment", boom)
    with pytest.raises(RuntimeError):
        seed_database(db, SEED_FILE, TODAY, reset=True)
    assert list_posts(connect(db)) == before


def run_script(*args):
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "seed.py"), *args],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8",
    )


def test_seed_script_runs_from_repo_root(tmp_path):
    db = str(tmp_path / "sub" / "cli.db")
    assert run_script("--help").returncode == 0
    first = run_script("--db", db, "--today", "2026-12-11")
    assert first.returncode == 0 and f"대상 DB: {db}" in first.stdout and "게시글" in first.stdout
    second = run_script("--db", db, "--today", "2026-12-11")
    assert second.returncode == 1 and "--reset" in second.stdout
