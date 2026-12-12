import re

from app.db import REPO_ROOT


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


def test_board_pages_link_to_assistant(client):
    for url in ("/", "/posts/1", "/new"):
        html = client.get(url).get_data(as_text=True)
        assert re.search(r'<nav\b[^>]*>.*?<a\b[^>]*\bhref="/assistant"', html, re.S), url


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
