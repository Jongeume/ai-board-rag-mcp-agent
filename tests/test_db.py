from app import create_app, db as db_mod
from app.db import REPO_ROOT, connect, default_db_path, init_db


def test_init_db_creates_four_tables(db_path):
    conn = connect(str(db_path))
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"posts", "comments", "tags", "post_tags"} <= names


def test_init_db_resets_data_with_comments_and_tags(db_path):
    conn = connect(str(db_path))
    conn.execute("INSERT INTO posts(title, body, author, created_at) VALUES ('t','b','a','2026-12-01T00:00:00')")
    conn.execute("INSERT INTO comments(post_id, author, body, created_at) VALUES (1,'a','c','2026-12-01T00:01:00')")
    conn.execute("INSERT INTO tags(name) VALUES ('os')")
    conn.execute("INSERT INTO post_tags(post_id, tag_id) VALUES (1, 1)")
    conn.commit(); conn.close()
    init_db(str(db_path))
    conn = connect(str(db_path))
    for table in ("posts", "comments", "tags", "post_tags"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_create_app_uses_config_database(app, db_path):
    assert app.config["DATABASE"] == str(db_path)


def test_connect_creates_missing_folder(tmp_path):
    path = tmp_path / "no" / "such" / "board.db"
    connect(str(path)).close()
    assert path.exists()


def test_app_initializes_empty_db_file(tmp_path):
    path = tmp_path / "empty.db"
    path.write_bytes(b"")
    create_app({"DATABASE": str(path), "TESTING": True})
    names = {r["name"] for r in connect(str(path)).execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "posts" in names


def test_default_db_path_rules(monkeypatch, tmp_path):
    default = str(REPO_ROOT / "instance" / "board.db")
    monkeypatch.delenv("DATABASE_PATH", raising=False)
    assert default_db_path() == default
    for empty in ("", "   "):
        monkeypatch.setenv("DATABASE_PATH", empty)
        assert default_db_path() == default
    monkeypatch.setenv("DATABASE_PATH", "x.db")
    assert default_db_path() == str(REPO_ROOT / "x.db")
    absolute = str(tmp_path / "abs.db")
    monkeypatch.setenv("DATABASE_PATH", absolute)
    assert default_db_path() == absolute


def test_resolve_repo_path_for_output(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    absolute = str(tmp_path / "rag.jsonl")
    assert db_mod.resolve_repo_path("data/rag_docs.jsonl") == str(REPO_ROOT / "data" / "rag_docs.jsonl")
    assert db_mod.resolve_repo_path(absolute) == absolute


def test_create_app_creates_missing_folder(tmp_path):
    path = tmp_path / "no" / "x.db"
    create_app({"DATABASE": str(path), "TESTING": True})
    names = {r["name"] for r in connect(str(path)).execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "posts" in names
