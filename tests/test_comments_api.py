import pytest

pytestmark = pytest.mark.integration


def test_add_comment_shows_in_detail(client):
    pid = client.post("/api/posts", json={"title": "t", "body": "b"}).get_json()["id"]
    r = client.post(f"/api/posts/{pid}/comments", json={"body": " 좋은 질문 ", "author": "student02"})
    assert r.status_code == 201 and r.get_json()["body"] == "좋은 질문"
    detail = client.get(f"/api/posts/{pid}").get_json()
    assert [c["author"] for c in detail["comments"]] == ["student02"]
    assert client.get("/api/posts").get_json()["posts"][0]["comment_count"] == 1


def test_comment_errors(client):
    assert client.post("/api/posts/9999/comments", json={"body": "x"}).status_code == 404
    pid = client.post("/api/posts", json={"title": "t", "body": "b"}).get_json()["id"]
    for payload in ({"body": "  "}, {"body": None}, {}):
        r = client.post(f"/api/posts/{pid}/comments", json=payload)
        assert r.status_code == 400 and r.get_json() == {"error": "댓글 내용은 필수입니다"}, payload
    r = client.post(f"/api/posts/{pid}/comments", data="x", content_type="text/plain")
    assert r.get_json() == {"error": "JSON 본문이 필요합니다"}
    r = client.post(f"/api/posts/{pid}/comments", json={"body": "x", "author": 123})
    assert r.status_code == 400 and r.get_json() == {"error": "작성자는 문자열이어야 합니다"}
    assert client.get(f"/api/posts/{pid}").get_json()["comments"] == []
