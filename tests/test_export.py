import collections
import json
import os
import shutil
import subprocess
import sys
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest

from app.db import REPO_ROOT, connect
from app.rag.export import export_chunks
from app.repo import list_posts, list_posts_full
from app.seed import seed_database


SEED_FILE = str(REPO_ROOT / "seed" / "posts.json")
BUILD_DOCS_SCRIPT = str(REPO_ROOT / "scripts" / "build_docs.py")
UNREACHABLE_DB = "postgresql://board:board@127.0.0.1:1/x"


def test_seed_to_jsonl(pg_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "out" / "rag.jsonl"
    seed_database(pg_url, SEED_FILE, date(2026, 12, 11))
    n_posts, n_chunks = export_chunks(pg_url, str(out))
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert n_posts >= 30 and n_chunks == len(rows)
    with closing(connect(pg_url)) as conn:
        db_ids = {p["id"] for p in list_posts(conn)}
        posts = list_posts_full(conn)
    assert {r["metadata"]["post_id"] for r in rows} == db_ids
    assert len({r["chunk_id"] for r in rows}) == len(rows)
    per_post = collections.Counter(r["metadata"]["post_id"] for r in rows)
    assert sum(n >= 2 for n in per_post.values()) >= 3
    assert all({"post_id", "title"} <= set(r["metadata"]) for r in rows)
    for p in posts:
        for c in p["comments"]:
            line_start = f"- {c['author']}: {c['body']}"[:40]
            assert any(line_start in r["text"] for r in rows if r["metadata"]["post_id"] == p["id"]), c

def test_build_docs_script_runs_from_repo_root(pg_url, tmp_path):
    out = str(tmp_path / "o" / "rag.jsonl")
    seed_database(pg_url, SEED_FILE, date(2026, 12, 11))

    def run(*args):
        return subprocess.run(
            [sys.executable, BUILD_DOCS_SCRIPT, *args], cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8"
        )

    assert run("--help").returncode == 0
    r = run("--db", pg_url, "--out", out)
    assert r.returncode == 0 and "게시글" in r.stdout and "chunk" in r.stdout
    assert "대상 DB: " in r.stdout
    if urlsplit(pg_url).password is not None:
        assert "***@" in r.stdout
        assert pg_url not in r.stdout


@pytest.mark.integration
def test_export_unreachable_db_leaves_no_file(tmp_path):
    out = tmp_path / "out" / "rag.jsonl"

    with pytest.raises(psycopg.OperationalError):
        export_chunks(UNREACHABLE_DB, str(out))

    assert not out.parent.exists()


@pytest.mark.integration
def test_build_docs_reports_unreachable_db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "out" / "rag.jsonl"
    result = subprocess.run(
        [sys.executable, BUILD_DOCS_SCRIPT, "--db", UNREACHABLE_DB, "--out", str(out)],
        capture_output=True, text=True, encoding="utf-8",
    )

    assert result.returncode == 1
    assert len(result.stdout.splitlines()) == 1
    assert "Traceback" not in result.stdout + result.stderr
    assert not out.parent.exists()


@pytest.fixture
def relative_script_paths(tmp_path):
    repo_root = REPO_ROOT
    if tmp_path.drive != repo_root.drive:
        # Windows relative paths cannot cross drives.
        repo_root = tmp_path / "repo"
        for directory in ("app", "scripts", "seed"):
            shutil.copytree(
                REPO_ROOT / directory, repo_root / directory,
                ignore=shutil.ignore_patterns("__pycache__"),
            )

    relative_dir = Path(os.path.relpath(tmp_path, repo_root))
    # Keep outputs inside tmp_path even if a script resolves paths against cwd.
    nested_dirs = ["nested"] * relative_dir.parts.count("..")
    cwd = tmp_path.joinpath("cwd", *nested_dirs)
    cwd.mkdir(parents=True)
    return repo_root, cwd, relative_dir


def test_seed_script_uses_database_url_from_outside_repo(pg_url, tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", pg_url)
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "seed.py"), "--today", "2026-12-11"],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8",
    )

    assert result.returncode == 0, (result.stdout, result.stderr)
    with closing(connect(pg_url)) as conn:
        assert len(list_posts(conn)) >= 30


def test_build_docs_resolves_relative_output_from_outside_repo(pg_url, relative_script_paths):
    repo_root, cwd, relative_dir = relative_script_paths
    out = relative_dir / "rag.jsonl"
    seed_database(pg_url, SEED_FILE, date(2026, 12, 11))
    result = subprocess.run(
        [sys.executable, "-B", str(repo_root / "scripts" / "build_docs.py"),
         "--db", pg_url, "--out", str(out)],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8",
    )

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert (repo_root / out).is_file()
    assert not (cwd / out).exists()
