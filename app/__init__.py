import os
from contextlib import closing

from dotenv import load_dotenv
from flask import Flask, request
from werkzeug.exceptions import HTTPException, InternalServerError

from .ai_api import ai_api as ai_blueprint
from .db import REPO_ROOT, close_db, connect, default_db_path, init_db, resolve_repo_path
from .posts import posts as posts_blueprint
from .rag.ask import MIN_SCORE
from .rag.embeddings import DEFAULT_EMBED_MODEL


_AI_PATH_DEFAULTS = {
    "RAG_INDEX_PATH": "data/chroma",
    "TOOL_LOG_PATH": "data/logs/tool_calls.jsonl",
    "AGENT_LOG_PATH": "data/logs/agent_runs.jsonl",
}
_AI_DEFAULTS = {
    **_AI_PATH_DEFAULTS,
    "GEMINI_EMBED_MODEL": DEFAULT_EMBED_MODEL,
    "RAG_MIN_SCORE": MIN_SCORE,
    "DUP_HIGH": 0.85,
    "DUP_MEDIUM": 0.70,
}


_API_ERROR_MESSAGES = {
    404: "요청한 API를 찾을 수 없습니다",
    405: "허용되지 않은 요청 방식입니다",
    500: "서버 오류가 발생했습니다",
}


def _is_api_path(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def create_app(config: dict | None = None) -> Flask:
    load_dotenv()
    app = Flask(__name__, static_folder=str(REPO_ROOT / "static"), static_url_path="/static")
    app.config.from_mapping(DATABASE=default_db_path())
    app.config.from_mapping({key: os.getenv(key, "").strip() or default for key, default in _AI_DEFAULTS.items()})
    if config is not None:
        app.config.update(config)
    for key in _AI_PATH_DEFAULTS:
        app.config[key] = resolve_repo_path(str(app.config[key]))

    db_path = app.config["DATABASE"]
    with closing(connect(db_path)) as conn, conn:
        # Keep concurrent app starts from resetting each other's database.
        conn.execute("BEGIN IMMEDIATE")
        posts = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'posts'"
        ).fetchone()
        if posts is None:
            init_db(db_path, conn)

    app.teardown_appcontext(close_db)
    app.register_blueprint(posts_blueprint)
    app.register_blueprint(ai_blueprint)

    @app.get("/")
    def index_page():
        return app.send_static_file("index.html")

    @app.get("/new")
    def new_page():
        return app.send_static_file("new.html")

    @app.get("/assistant")
    def assistant_page():
        return app.send_static_file("assistant.html")

    @app.get("/posts/<int:post_id>")
    def post_page(post_id: int):
        return app.send_static_file("post.html")

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        message = _API_ERROR_MESSAGES.get(error.code)
        if message is None or not _is_api_path(request.path):
            return error

        response = error.get_response()
        response.set_data(app.json.dumps({"error": message}))
        response.mimetype = "application/json"
        return response

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        if not _is_api_path(request.path):
            raise error

        app.logger.exception("Unexpected API error")
        return handle_http_error(InternalServerError())

    return app
