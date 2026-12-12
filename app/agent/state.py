from operator import add
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


RouteIntent = Literal["rag_qa", "duplicate_check", "writing_help", "thread_summary"]
Intent = RouteIntent | Literal["check_draft"]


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
    intent: Intent
    matched: list[str]
    route_source: Literal["llm", "rules", "mode"]
    messages: Annotated[list[AnyMessage], add_messages]
    steps: Annotated[list[dict], add]
    tools_used: list[str]
    failures: Annotated[list[str], add]
    call_counts: dict[str, int]
    seen_calls: set[tuple[str, str]]
    step_count: int
    supplemented: bool
    result: dict
    answer: str
