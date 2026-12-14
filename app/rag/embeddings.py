import math
import os
from typing import Literal

from google import genai
from google.genai import types

from app import llm


DEFAULT_EMBED_MODEL = "gemini-embedding-001"
MAX_EMBED_CHARS = 2000
_BATCH_SIZE = 100
_TASK_TYPES = {"document": "RETRIEVAL_DOCUMENT", "query": "RETRIEVAL_QUERY"}


def _call_embed(texts: list[str], task_type: str, api_key: str, model: str) -> list[list[float]]:
    client = genai.Client(api_key=api_key, http_options=llm._http_options())
    response = client.models.embed_content(
        model=model,
        contents=texts,
        config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=768),
    )
    return [embedding.values or [] for embedding in response.embeddings or []]


def embed_texts(texts: list[str], task: Literal["document", "query"]) -> list[list[float]]:
    if not texts:
        return []

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise llm.LLMError("GEMINI_API_KEY가 설정되지 않았습니다")

    model = os.environ.get("GEMINI_EMBED_MODEL", "").strip() or DEFAULT_EMBED_MODEL
    task_type = _TASK_TYPES[task]
    vectors = []
    for start in range(0, len(texts), _BATCH_SIZE):
        batch = [text[:MAX_EMBED_CHARS] for text in texts[start:start + _BATCH_SIZE]]
        try:
            embeddings = _call_embed(batch, task_type, api_key, model)
        except Exception as exc:
            raise llm.LLMError(llm._classify_error(exc)) from exc

        if len(embeddings) != len(batch):
            raise llm.LLMError("Gemini 임베딩 결과 개수가 입력과 다릅니다")
        for vector in embeddings:
            norm = math.hypot(*vector)
            if not norm or not math.isfinite(norm):
                raise llm.LLMError("Gemini가 정규화할 수 없는 임베딩을 돌려주었습니다")
            vectors.append([value / norm for value in vector])
    return vectors
