import json
import logging
import math
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from flask import Flask
from pydantic import BaseModel, ValidationError

from app import _AI_DEFAULTS, db, llm, repo
from app.rag import embeddings, store

from . import tools


logger = logging.getLogger(__name__)


@dataclass
class ToolContext:
    # 임시 : 이름 정리(database_url)는 feat/agent-goal-loop 와 merge 뒤 v2 마무리에서
    db_path: str
    index_path: str | Path
    tool_log_path: str | Path
    embed: Callable[[list[str], str], list[list[float]]]
    generate: Callable[[str], str]
    min_score: float = _AI_DEFAULTS["RAG_MIN_SCORE"]
    dup_high: float = _AI_DEFAULTS["DUP_HIGH"]
    dup_medium: float = _AI_DEFAULTS["DUP_MEDIUM"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    model: type[BaseModel]
    handler: Callable[[BaseModel, ToolContext], object]


_TOOLS = {definition[0]: ToolSpec(*definition) for definition in tools.TOOL_DEFINITIONS}


def _context_from_settings(settings: Mapping, db_path: str, index_path: str = "") -> ToolContext:
    def path(key: str) -> str:
        value = str(settings.get(key) or "").strip() or _AI_DEFAULTS[key]
        return db.resolve_repo_path(value)

    def threshold(key: str) -> float:
        default = _AI_DEFAULTS[key]
        try:
            value = float(settings.get(key, default))
        except (TypeError, ValueError, OverflowError):
            return default
        return value if math.isfinite(value) else default

    return ToolContext(
        db_path=db_path,
        index_path=index_path or db_path,
        tool_log_path=path("TOOL_LOG_PATH"),
        embed=lambda texts, task: embeddings.embed_texts(texts, task),
        generate=lambda prompt: llm.generate(prompt),
        min_score=threshold("RAG_MIN_SCORE"),
        dup_high=threshold("DUP_HIGH"),
        dup_medium=threshold("DUP_MEDIUM"),
    )


def context_from_app(app: Flask) -> ToolContext:
    value = str(app.config.get("DATABASE") or "").strip()
    db_path = value or db.default_database_url()
    index_path = str(app.config.get("RAG_INDEX_PATH") or "").strip()
    return _context_from_settings(app.config, db_path, index_path)


def context_from_env() -> ToolContext:
    return _context_from_settings(os.environ, db.default_database_url())


def list_tools() -> list[dict]:
    return [
        {"name": spec.name, "description": spec.description, "input_schema": spec.model.model_json_schema()}
        for spec in _TOOLS.values()
    ]


def _error(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


def _execute(name: str, args: object, ctx: ToolContext) -> dict:
    spec = _TOOLS.get(name)
    if spec is None:
        return _error("unknown_tool", f"알 수 없는 도구입니다: {name}")
    if not isinstance(args, dict):
        return _error("invalid_input", "args: 객체여야 합니다")

    try:
        inputs = spec.model.model_validate(args)
    except ValidationError as error:
        messages = []
        for issue in error.errors():
            field = ".".join(map(str, issue["loc"])) or "args"
            messages.append(f"{field}: {issue['msg']}")
        return _error("invalid_input", "; ".join(messages))

    return {"ok": True, "result": spec.handler(inputs, ctx)}


def _write_log(name: str, args: object, ctx: ToolContext, caller: str, response: dict, start: float) -> None:
    try:
        encoded_args = json.dumps(args, ensure_ascii=False, default=str)
    except Exception:
        encoded_args = "<기록할 수 없는 인자>"
    entry = {
        "ts": repo.now_iso(),
        "caller": caller,
        "tool": name,
        "args": encoded_args[:200],
        "ok": response["ok"],
        "error_code": response["error"]["code"] if not response["ok"] else None,
        "duration_ms": (perf_counter() - start) * 1000,
    }
    path = Path(ctx.tool_log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")


def call_tool(name: str, args: object, ctx: ToolContext, caller: str = "test") -> dict:
    start = perf_counter()
    try:
        response = _execute(name, args, ctx)
    except tools.PostNotFoundError as error:
        response = _error("not_found", str(error))
    except (llm.LLMError, store.IndexMissingError, store.IndexMismatchError) as error:
        response = _error("upstream_error", str(error))
    except Exception:
        response = _error("internal_error", "서버 오류가 발생했습니다")

    try:
        _write_log(name, args, ctx, caller, response, start)
    except Exception:
        logger.exception("도구 호출 로그를 저장하지 못했습니다")
    return response
