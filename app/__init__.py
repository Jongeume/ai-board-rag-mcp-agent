from contextlib import closing

from dotenv import load_dotenv
from flask import Flask

from .db import REPO_ROOT, close_db, connect, default_db_path, init_db


def create_app(config: dict | None = None) -> Flask:
    load_dotenv()
    app = Flask(__name__, static_folder=str(REPO_ROOT / "static"), static_url_path="/static")
    app.config.from_mapping(DATABASE=default_db_path())
    if config is not None:
        app.config.update(config)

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
    return app
