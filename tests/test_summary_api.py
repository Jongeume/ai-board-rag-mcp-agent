import pytest

from app import llm
from app.summary import build_summary_prompt


def test_prompt_contains_post_with_or_without_comments():
    post = {"title": "T", "body": "B", "tags": ["os"], "comments": [{"author": "s2", "body": "C"}]}
    p = build_summary_prompt(post)
    assert all(s in p for s in ["T", "B", "os", "s2", "C", "질문 요지", "댓글 흐름", "결론"])
    p = build_summary_prompt({"title": "T", "body": "B", "tags": [], "comments": []})
    assert all(s in p for s in ["T", "B", "질문 요지", "댓글 흐름", "결론 없음"])


@pytest.mark.integration
def test_summary_ok(client, monkeypatch):
    monkeypatch.setattr(llm, "generate", lambda prompt: "질문 요지: x")
    pid = client.post("/api/posts", json={"title": "t", "body": "b"}).get_json()["id"]
    r = client.post(f"/api/posts/{pid}/summary")
    assert r.status_code == 200 and r.get_json() == {"summary": "질문 요지: x"}


@pytest.mark.integration
def test_summary_llm_failure_is_503(client, monkeypatch):
    msg = "무료 호출 한도를 넘었습니다. 분당 한도면 잠시 후, 일일 한도면 내일 다시 시도하세요"

    def fail(prompt):
        raise llm.LLMError(msg)

    monkeypatch.setattr(llm, "generate", fail)
    pid = client.post("/api/posts", json={"title": "t", "body": "b"}).get_json()["id"]
    r = client.post(f"/api/posts/{pid}/summary")
    assert r.status_code == 503 and r.get_json() == {"error": msg}


@pytest.mark.integration
def test_summary_missing_post_404(client):
    assert client.post("/api/posts/9999/summary").status_code == 404
