import math

from flask import Blueprint, current_app

from app import llm
from app.posts import read_json_object, require_text
from app.rag import embeddings, store
from app.rag.ask import MIN_SCORE, answer_question


ai_api = Blueprint("ai_api", __name__, url_prefix="/api")


def _min_score() -> float:
    try:
        value = float(current_app.config["RAG_MIN_SCORE"])
    except (TypeError, ValueError, OverflowError):
        return MIN_SCORE
    return value if math.isfinite(value) else MIN_SCORE


@ai_api.post("/rag/ask")
def rag_ask():
    data = read_json_object()
    question = require_text(data.get("question"))
    if question is None:
        return {"error": "질문은 필수입니다"}, 400
    if len(data["question"]) > 500:
        return {"error": "질문은 500자 이하여야 합니다"}, 400

    k = data.get("k", 5)
    if type(k) is not int or not 1 <= k <= 10:
        return {"error": "k는 1부터 10까지의 정수여야 합니다"}, 400

    try:
        return answer_question(
            question,
            current_app.config["RAG_INDEX_PATH"],
            embeddings.embed_texts,
            llm.generate,
            k=k,
            min_score=_min_score(),
        )
    except (store.IndexMissingError, store.IndexMismatchError, llm.LLMError) as error:
        return {"error": str(error)}, 503


def _read_draft(value) -> dict | None:
    """draft 를 {title, body, tags} 로 검사해 돌려준다 (잘못되면 None 과 구분하려 예외 대신 ValueError)."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("초안은 객체여야 합니다")
    draft = {}
    for key in ("title", "body"):
        if key in value and value[key] is not None:
            if not isinstance(value[key], str):
                raise ValueError(f"초안 {key}은(는) 문자열이어야 합니다")
            draft[key] = value[key]
    tags = value.get("tags")
    if tags is not None:
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise ValueError("초안 tags는 문자열 목록이어야 합니다")
        draft["tags"] = tags
    return draft


@ai_api.post("/agent/run")
def agent_run():
    # app/__init__ 이 이 파일을 먼저 불러오므로 agent · mcp 는 여기서 늦게 불러온다 (순환 import 방지)
    from app.agent import chat_model, run
    from app.mcp.registry import context_from_app

    data = read_json_object()
    request_text = require_text(data.get("request"))
    if request_text is None:
        return {"error": "요청은 필수입니다"}, 400
    if len(data["request"]) > 1000:
        return {"error": "요청은 1000자 이하여야 합니다"}, 400
    try:
        draft = _read_draft(data.get("draft"))
    except ValueError as error:
        return {"error": str(error)}, 400

    mode = data.get("mode")
    if mode is not None and mode != "check":
        return {"error": "mode는 check만 쓸 수 있습니다"}, 400
    if mode == "check" and require_text((draft or {}).get("body")) is None:
        return {"error": "점검할 초안 본문이 필요합니다"}, 400

    post_id = data.get("post_id")
    if post_id is not None and (type(post_id) is not int or post_id < 1):
        return {"error": "post_id는 1 이상의 정수여야 합니다"}, 400

    try:
        model = chat_model.make_chat_model()
    except Exception:
        model = None
    return run.run_request(data["request"], draft, mode, post_id, context_from_app(current_app), model=model)
