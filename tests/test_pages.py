import pathlib, re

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
    files = sorted(pathlib.Path("static/js").glob("*.js"))
    assert {f.name for f in files} >= {"api.js", "list.js", "post.js", "new.js"}
    return files

def test_scripts_never_inject_html():
    for js in js_files():
        src = js.read_text(encoding="utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            assert bad not in src, (js, bad)

def test_html_has_no_inline_script():
    pages = sorted(pathlib.Path("static").glob("*.html"))
    assert {p.name for p in pages} >= {"index.html", "post.html", "new.html"}
    for html in pages:
        for tag in re.findall(r"<script[^>]*>", html.read_text(encoding="utf-8")):
            assert "src=" in tag, (html, tag)

def test_empty_state_texts_exist():
    js = "".join(p.read_text(encoding="utf-8") for p in js_files())
    assert "아직 게시글이 없습니다" in js and "댓글이 없습니다" in js
