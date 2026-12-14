import re

import pytest

from app.db import REPO_ROOT


@pytest.mark.integration
def test_assistant_page(client):
    response = client.get("/assistant")
    assert response.status_code == 200
    assert response.mimetype == "text/html"

    html = response.get_data(as_text=True)
    assert re.search(r'<textarea\b[^>]*\bid="assistant-question"', html)
    button = re.search(r'<button\b([^>]*)>게시판에 질문</button>', html)
    assert button is not None
    assert 'id="ask-btn"' in button[1]
    assert 'type="button"' in button[1]
    assert 'id="assistant-answer"' in html
    assert re.search(r'<ul\b[^>]*\bid="assistant-sources"', html)
    for script in ("api.js", "assistant.js"):
        assert re.search(rf'<script\b[^>]*\bsrc="/static/js/{re.escape(script)}"', html)
        assert client.get(f"/static/js/{script}").status_code == 200

    agent_button = re.search(r'<button\b([^>]*)>Agent 에게 맡기기</button>', html)
    assert agent_button is not None and 'id="agent-btn"' in agent_button[1] and 'type="button"' in agent_button[1]
    for ident in ("agent-post-id", "agent-draft", "agent-tools", "agent-failures", "agent-steps"):
        assert f'id="{ident}"' in html, ident
    source = (REPO_ROOT / "static" / "js" / "assistant.js").read_text(encoding="utf-8")
    assert "/api/agent/run" in source


@pytest.mark.integration
def test_board_pages_link_to_assistant(client):
    for url in ("/", "/posts/1", "/new"):
        html = client.get(url).get_data(as_text=True)
        assert re.search(r'<nav\b[^>]*>.*?<a\b[^>]*\bhref="/assistant"', html, re.S), url


@pytest.mark.integration
def test_pages_have_fixed_ids(client):
    cases = {"/": ["post-list", "new-post-link"],
             "/new": ["post-form", "post-error"],
             "/posts/1": ["post-title", "post-body", "comment-list", "comment-form", "comment-error",
                          "summary-btn", "summary-result"]}
    for url, ids in cases.items():
        html = client.get(url).get_data(as_text=True)
        for i in ids:
            assert f'id="{i}"' in html, (url, i)

def js_files():
    files = sorted((REPO_ROOT / "static" / "js").glob("*.js"))
    assert {f.name for f in files} >= {"api.js", "list.js", "post.js", "new.js"}
    return files

def test_scripts_never_inject_html(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for js in js_files():
        src = js.read_text(encoding="utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            assert bad not in src, (js, bad)

def test_html_has_no_inline_script():
    pages = sorted((REPO_ROOT / "static").glob("*.html"))
    assert {p.name for p in pages} >= {"index.html", "post.html", "new.html"}
    for html in pages:
        for tag in re.findall(r"<script[^>]*>", html.read_text(encoding="utf-8")):
            assert "src=" in tag, (html, tag)

def test_empty_state_texts_exist():
    js = "".join(p.read_text(encoding="utf-8") for p in js_files())
    assert "아직 게시글이 없습니다" in js and "댓글이 없습니다" in js


def test_fetch_error_messages():
    source = (REPO_ROOT / "static" / "js" / "api.js").read_text(encoding="utf-8")
    assert "서버에 연결할 수 없습니다" in source
    assert "서버 응답을 읽을 수 없습니다 (HTTP ${response.status})" in source


def test_run_disables_debug():
    source = (REPO_ROOT / "run.py").read_text(encoding="utf-8")
    assert "debug=True" not in source
    assert "debug=False" in source


@pytest.mark.integration
def test_new_page_has_ai_check_controls(client):
    html = client.get("/new").get_data(as_text=True)
    for ident in ("ai-check-btn", "ai-check-panel", "ai-check-error", "apply-title-btn", "apply-tags-btn"):
        assert f'id="{ident}"' in html, ident
        button = re.search(rf'<button\b[^>]*\bid="{ident}"[^>]*>', html)
        if ident.endswith("-btn"):
            assert button is not None and 'type="button"' in button[0], ident
    assert re.search(r'<button\b[^>]*\btype="submit"[^>]*>저장</button>', html)
    assert len(re.findall(r'type="submit"', html)) == 1
    source = (REPO_ROOT / "static" / "js" / "new.js").read_text(encoding="utf-8")
    assert 'button[type=submit]' in source
    assert "/api/agent/run" in source
    assert "이 초안을 점검해줘" in source
