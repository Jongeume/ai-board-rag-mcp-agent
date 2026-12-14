from operator import add
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


RouteIntent = Literal["rag_qa", "duplicate_check", "writing_help", "thread_summary"]
Intent = RouteIntent | Literal["check_draft"]
NO_CHAT_MODEL = "채팅 모델을 사용할 수 없습니다"


class Draft(TypedDict, total=False):
    title: str
    body: str
    tags: list[str]


class AgentState(TypedDict, total=False):
    run_id: str
    request: str
    draft: Draft | None
    mode: str | None
    post_id: int | None
    model_error: str
    intent: Intent
    matched: list[str]
    route_source: Literal["llm", "rules", "mode"]
    messages: Annotated[list[AnyMessage], add_messages]
    steps: Annotated[list[dict], add]
    tools_used: list[str]
    failures: Annotated[list[str], add]
    call_counts: dict[str, int]
    seen_calls: set[tuple[str, str]]
    iterations: int
    attempts: int
    unfillable: dict[str, str]
    reminded: bool
    selection: Literal["tools", "invalid", "end"]
    selection_failed: bool
    reminder_pending: bool
    recent_failures: list[str]
    result: dict
    answer: str
