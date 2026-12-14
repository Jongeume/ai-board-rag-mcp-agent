import os

import httpx2
from google import genai
from google.genai import types


# 무료 등급: https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite
DEFAULT_MODEL = "gemini-3.1-flash-lite"
TIMEOUT_SECONDS = 30


class LLMError(Exception):
    pass


def current_model() -> str:
    return os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def _http_options() -> types.HttpOptions:
    # SDK의 timeout 단위는 밀리초다.
    return types.HttpOptions(timeout=TIMEOUT_SECONDS * 1000)


def _call_gemini(prompt: str, api_key: str, model: str) -> str | None:
    client = genai.Client(api_key=api_key, http_options=_http_options())
    return client.models.generate_content(model=model, contents=prompt).text


def _classify_error(exc: Exception) -> str:
    if getattr(exc, "code", None) == 429:
        return "무료 호출 한도를 넘었습니다. 분당 한도면 잠시 후, 일일 한도면 내일 다시 시도하세요"
    if isinstance(exc, (TimeoutError, httpx2.TimeoutException)):
        return "Gemini 응답이 30초 안에 오지 않았습니다"
    return f"Gemini 호출 실패: {exc}"[:200]


def generate(prompt: str) -> str:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise LLMError("GEMINI_API_KEY가 설정되지 않았습니다")

    try:
        reply = _call_gemini(prompt, api_key, current_model())
    except Exception as exc:
        raise LLMError(_classify_error(exc)) from exc

    if reply is None or not reply.strip():
        raise LLMError("Gemini가 빈 응답을 돌려주었습니다")
    return reply


_real_call_gemini = _call_gemini
