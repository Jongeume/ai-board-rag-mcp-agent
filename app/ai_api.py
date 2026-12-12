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
