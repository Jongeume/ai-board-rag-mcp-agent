import os

from langchain_google_genai import ChatGoogleGenerativeAI

from app import llm


def make_chat_model() -> ChatGoogleGenerativeAI:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise llm.LLMError("GEMINI_API_KEY가 설정되지 않았습니다")

    return ChatGoogleGenerativeAI(
        model=llm.current_model(),
        google_api_key=api_key,
        max_retries=0,
        timeout=llm.TIMEOUT_SECONDS,
    )
