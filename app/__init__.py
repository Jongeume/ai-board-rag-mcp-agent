import os
from contextlib import closing

import psycopg
from dotenv import load_dotenv
from flask import Flask, request
from werkzeug.exceptions import HTTPException, InternalServerError

from .ai_api import ai_api as ai_blueprint
from .db import REPO_ROOT, close_db, connect, default_database_url, ensure_schema, resolve_repo_path
from .posts import posts as posts_blueprint
from .rag.ask import MIN_SCORE
from .rag.embeddings import DEFAULT_EMBED_MODEL


_AI_PATH_DEFAULTS = {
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
    app.config.from_mapping(DATABASE_URL=default_database_url())
    app.config.from_mapping({key: os.getenv(key, "").strip() or default for key, default in _AI_DEFAULTS.items()})
    if config is not None:
        app.config.update(config)
    for key in _AI_PATH_DEFAULTS:
        app.config[key] = resolve_repo_path(str(app.config[key]))

    with closing(connect(app.config["DATABASE_URL"])) as conn, conn.transaction():
        ensure_schema(conn)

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

        if isinstance(error, psycopg.OperationalError):
            return {"error": "데이터베이스에 연결할 수 없습니다. PostgreSQL 이 켜져 있는지 확인하세요"}, 503

        app.logger.exception("Unexpected API error")
        return handle_http_error(InternalServerError())

    return app
