import re
from typing import Annotated

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, ConfigDict, Field

from app.agent.state import AgentState, Draft, Intent, NO_CHAT_MODEL, RouteIntent
from app.mcp.tools import MAX_POST_ID


class RouteDecision(BaseModel):
    model_config = ConfigDict(strict=True)

    intent: RouteIntent
    post_id: Annotated[int, Field(ge=1)] | None = None
    reason: str = ""


_RULES: tuple[tuple[Intent, tuple[str, ...]], ...] = (
    ("thread_summary", ("댓글", "요약", "흐름")),
    ("duplicate_check", ("중복", "올려도", "새 글로")),
    ("rag_qa", ("찾아", "알려", "설명", "있나", "어떤 글")),
)
_POST_NUMBER = re.compile(r"#(\d+)|제?(?<!\d)(\d+)\s*번\s*(?:게시)?글")
_PARTICLES = "은는이가을를에의와과도로"
_STOP_WORDS = set(
    "이 그 저 글 게시글 질문 좀 해줘 알려줘 찾아줘 정리해줘 요약해줘 추천해줘 주세요 부탁해".split()
)


def _has_draft_body(draft: Draft | None) -> bool:
    return bool(draft and draft.get("body", "").strip())


def extract_post_id(request: str) -> int | None:
    for number in _POST_NUMBER.finditer(request):
        try:
            parsed = int(number[1] or number[2])
        except ValueError:
            continue
        if 1 <= parsed <= MAX_POST_ID:
            return parsed
    return None


def classify_rules(
    request: str, draft: Draft | None, mode: str | None, post_id: int | None
) -> AgentState:
    if mode == "check" and _has_draft_body(draft):
        return {"intent": "check_draft", "post_id": post_id, "matched": ["check"]}

    for intent, keywords in _RULES:
        matched = [keyword for keyword in keywords if keyword in request]
        if matched:
            if intent == "thread_summary" and post_id is None:
                parsed = extract_post_id(request)
                if parsed is not None and 1 <= parsed <= MAX_POST_ID:
                    post_id = parsed
            return {"intent": intent, "post_id": post_id, "matched": matched}

    fields = [keyword for keyword in ("제목", "태그") if keyword in request]
    actions = [keyword for keyword in ("추천", "다듬", "지어", "고쳐") if keyword in request]
    if fields and actions:
        return {"intent": "writing_help", "post_id": post_id, "matched": fields + actions}
    return {"intent": "rag_qa", "post_id": post_id, "matched": []}


def extract_keyword(request: str) -> str | None:
    tokens = []
    for word in request.split():
        word = word.strip(".,!?…:;\"'()[]{}")
        if word in _STOP_WORDS:
            continue
        if word and word[-1] in _PARTICLES:
            word = word[:-1]
        if len(word) > 1 and word not in _STOP_WORDS and not re.fullmatch(r"#\d+", word):
            tokens.append(word)
    return max(tokens, key=len)[:100] if tokens else None


def route(state: AgentState, model: BaseChatModel | None) -> AgentState:
    request = state.get("request", "")
    draft, mode, post_id = state.get("draft"), state.get("mode"), state.get("post_id")
    if mode == "check" and _has_draft_body(draft):
        return {**classify_rules(request, draft, mode, post_id), "route_source": "mode"}

    reason = state.get("model_error", NO_CHAT_MODEL)
    if model is not None:
        prompt = (
            "게시판 요청의 유형을 하나 고르고, 요청에 대상 글 번호가 있으면 추출하세요.\n"
            "rag_qa: 관련 게시글을 찾거나 게시글 근거로 답변\n"
            "duplicate_check: 초안이나 질문을 새 글로 올려도 될지 중복 점검\n"
            "writing_help: 작성할 글의 제목이나 태그 추천 및 다듬기\n"
            "thread_summary: 특정 게시글의 본문, 댓글 또는 댓글 흐름 요약\n"
            f"대상 글 번호: {post_id if post_id is not None else '없음'}\n"
            f"초안 본문 유무: {'있음' if _has_draft_body(draft) else '없음'}\n"
            f"요청: {request}"
        )
        try:
            decision = RouteDecision.model_validate(
                model.with_structured_output(RouteDecision).invoke(prompt)
            )
            if post_id is None and decision.post_id is not None and decision.post_id > MAX_POST_ID:
                raise ValueError("대상 글 번호가 SQLite 정수 범위를 벗어났습니다")
            return {
                "intent": decision.intent,
                "post_id": post_id if post_id is not None else decision.post_id,
                "matched": [],
                "route_source": "llm",
            }
        except Exception as exc:
            reason = str(exc) or type(exc).__name__

    return {
        **classify_rules(request, draft, mode, post_id),
        "route_source": "rules",
        "failures": [f"요청 분류 LLM 실패, 규칙으로 분류: {reason}"],
    }
