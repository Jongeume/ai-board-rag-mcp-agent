import collections
import json
import subprocess
import sys
from datetime import date

import pytest

from app.db import REPO_ROOT, connect
from app.rag.export import export_chunks
from app.repo import list_posts, list_posts_full
from app.seed import seed_database


SEED_FILE = str(REPO_ROOT / "seed" / "posts.json")
BUILD_DOCS_SCRIPT = str(REPO_ROOT / "scripts" / "build_docs.py")


def test_seed_to_jsonl(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db, out = str(tmp_path / "s.db"), tmp_path / "out" / "rag.jsonl"
    seed_database(db, SEED_FILE, date(2026, 12, 11))
    n_posts, n_chunks = export_chunks(db, str(out))
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert n_posts >= 30 and n_chunks == len(rows)
    db_ids = {p["id"] for p in list_posts(connect(db))}
    assert {r["metadata"]["post_id"] for r in rows} == db_ids
    assert len({r["chunk_id"] for r in rows}) == len(rows)
    per_post = collections.Counter(r["metadata"]["post_id"] for r in rows)
    assert sum(n >= 2 for n in per_post.values()) >= 3
    assert all({"post_id", "title"} <= set(r["metadata"]) for r in rows)
    posts = list_posts_full(connect(db))
    for p in posts:
        for c in p["comments"]:
            line_start = f"- {c['author']}: {c['body']}"[:40]
            assert any(line_start in r["text"] for r in rows if r["metadata"]["post_id"] == p["id"]), c

def test_build_docs_script_runs_from_repo_root(tmp_path):
    db, out = str(tmp_path / "s.db"), str(tmp_path / "o" / "rag.jsonl")
    seed_database(db, SEED_FILE, date(2026, 12, 11))
    run = lambda *a: subprocess.run([sys.executable, BUILD_DOCS_SCRIPT, *a], cwd=REPO_ROOT,
                                    capture_output=True, text=True, encoding="utf-8")
    assert run("--help").returncode == 0
    r = run("--db", db, "--out", out)
    assert r.returncode == 0 and "게시글" in r.stdout and "chunk" in r.stdout


def test_export_missing_db_leaves_no_file(tmp_path):
    db = tmp_path / "missing" / "s.db"
    out = tmp_path / "rag.jsonl"

    with pytest.raises(FileNotFoundError) as error:
        export_chunks(str(db), str(out))

    assert str(error.value) == f"DB 파일이 없습니다: {db}"
    assert not db.exists()
    assert not out.exists()


def test_build_docs_reports_missing_db_from_outside_repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = tmp_path / "missing" / "s.db"
    out = tmp_path / "rag.jsonl"
    result = subprocess.run(
        [sys.executable, BUILD_DOCS_SCRIPT, "--db", str(db), "--out", str(out)],
        capture_output=True, text=True, encoding="utf-8",
    )

    assert result.returncode == 1
    assert result.stdout.splitlines() == [f"DB 파일이 없습니다: {db}"]
    assert not db.exists()
    assert not out.exists()
