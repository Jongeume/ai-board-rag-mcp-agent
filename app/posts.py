from flask import Blueprint, abort, make_response, request

from app.db import get_db
from app.llm import LLMError
from app.repo import add_comment, create_post, get_post, list_posts, normalize_tags, now_iso
from app.summary import summarize_post


posts = Blueprint("posts", __name__, url_prefix="/api/posts")


def read_json_object() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(make_response({"error": "JSON 본문이 필요합니다"}, 400))
    return data


def require_text(value) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    return None


def read_author(value) -> str:
    if value is not None and not isinstance(value, str):
        abort(make_response({"error": "작성자는 문자열이어야 합니다"}, 400))
    return require_text(value) or "anonymous"


@posts.get("")
def index():
    return {"posts": list_posts(get_db())}


@posts.get("/<int:post_id>")
def detail(post_id: int):
    post = get_post(get_db(), post_id)
    if post is None:
        return {"error": "게시글을 찾을 수 없습니다"}, 404
    return post


@posts.post("")
def create():
    data = read_json_object()
    title = require_text(data.get("title"))
    body = require_text(data.get("body"))
    if title is None or body is None:
        return {"error": "제목과 본문은 필수입니다"}, 400

    author = read_author(data.get("author"))
    raw_tags = data.get("tags")
    if raw_tags is not None and not isinstance(raw_tags, (str, list)):
        return {"error": "태그는 문자열이어야 합니다"}, 400
    if isinstance(raw_tags, list) and any(not isinstance(tag, str) for tag in raw_tags):
        return {"error": "태그는 문자열이어야 합니다"}, 400

    conn = get_db()
    post_id = create_post(conn, title, body, author, normalize_tags(raw_tags))
    return get_post(conn, post_id), 201


@posts.post("/<int:post_id>/comments")
def create_comment(post_id: int):
    conn = get_db()
    if get_post(conn, post_id) is None:
        return {"error": "게시글을 찾을 수 없습니다"}, 404

    data = read_json_object()
    body = require_text(data.get("body"))
    if body is None:
        return {"error": "댓글 내용은 필수입니다"}, 400

    author = read_author(data.get("author"))
    created_at = now_iso()
    comment_id = add_comment(conn, post_id, author, body, created_at=created_at)
    return {"id": comment_id, "author": author, "body": body, "created_at": created_at}, 201


@posts.post("/<int:post_id>/summary")
def summary(post_id: int):
    post = get_post(get_db(), post_id)
    if post is None:
        return {"error": "게시글을 찾을 수 없습니다"}, 404

    try:
        return {"summary": summarize_post(post)}
    except LLMError as error:
        return {"error": str(error)}, 503
