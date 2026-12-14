import app.posts as posts_mod
import pytest

from app.db import connect
from app.repo import create_post


pytestmark = pytest.mark.integration


def test_create_then_detail(client):
    r = client.post("/api/posts", json={"title": " 질문 ", "body": "본문", "author": "", "tags": "os, thread"})
    assert r.status_code == 201
    p = r.get_json()
    assert p["title"] == "질문" and p["author"] == "anonymous"
    assert p["tags"] == ["os", "thread"] and p["comments"] == []
    assert client.get(f"/api/posts/{p['id']}").get_json()["body"] == "본문"


def test_list_is_newest_first_with_fields(client, db_path):
    conn = connect(str(db_path))
    old = create_post(conn, "old", "b", "a", [], created_at="2026-12-01T09:00:00")
    tie1 = create_post(conn, "tie1", "b", "a", [], created_at="2026-12-02T09:00:00")
    tie2 = create_post(conn, "tie2", "b", "a", [], created_at="2026-12-02T09:00:00")
    conn.close()
    posts = client.get("/api/posts").get_json()["posts"]
    assert set(posts[0]) >= {"id", "title", "author", "tags", "created_at", "comment_count"}
    assert [p["id"] for p in posts] == [tie2, tie1, old]


def test_unexpected_error_is_json_500(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(posts_mod, "list_posts", boom)
    r = client.get("/api/posts")
    assert r.status_code == 500 and r.get_json() == {"error": "서버 오류가 발생했습니다"}


def test_missing_post_is_json_404(client):
    r = client.get("/api/posts/9999")
    assert r.status_code == 404 and r.get_json() == {"error": "게시글을 찾을 수 없습니다"}


def test_api_http_errors_are_json(client):
    for url in ("/api/nope", "/api/posts/abc", "/api"):
        r = client.get(url)
        assert r.status_code == 404 and r.get_json() == {"error": "요청한 API를 찾을 수 없습니다"}, url
    r = client.delete("/api/posts")
    assert r.status_code == 405 and r.get_json() == {"error": "허용되지 않은 요청 방식입니다"}


def test_api_root_handles_405_and_500_as_json(app, client):
    @app.get("/api")
    def boom():
        raise RuntimeError("x")

    r = client.delete("/api")
    assert r.status_code == 405 and r.get_json() == {"error": "허용되지 않은 요청 방식입니다"}
    r = client.get("/api")
    assert r.status_code == 500 and r.get_json() == {"error": "서버 오류가 발생했습니다"}


def test_create_rejects_bad_input_without_saving(client):
    not_json = {"error": "JSON 본문이 필요합니다"}
    assert client.post("/api/posts", data="x", content_type="text/plain").get_json() == not_json
    assert client.post("/api/posts", data="{bad", content_type="application/json").get_json() == not_json
    assert client.post("/api/posts", json=["t", "b"]).get_json() == not_json
    required = {"error": "제목과 본문은 필수입니다"}
    for payload in ({"title": "   ", "body": "b"}, {"title": None, "body": "b"},
                    {"title": 123, "body": "b"}, {"body": "b"}):
        r = client.post("/api/posts", json=payload)
        assert r.status_code == 400 and r.get_json() == required, payload
    for tags in (["ok", 1], 5, {"a": 1}):
        r = client.post("/api/posts", json={"title": "t", "body": "b", "tags": tags})
        assert r.status_code == 400 and r.get_json() == {"error": "태그는 문자열이어야 합니다"}, tags
    r = client.post("/api/posts", json={"title": "t", "body": "b", "author": 123})
    assert r.status_code == 400 and r.get_json() == {"error": "작성자는 문자열이어야 합니다"}
    assert client.get("/api/posts").get_json()["posts"] == []


def test_null_author_becomes_anonymous(client):
    r = client.post("/api/posts", json={"title": "t", "body": "b", "author": None})
    assert r.get_json()["author"] == "anonymous"
