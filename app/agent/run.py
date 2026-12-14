import asyncio

from app.agent import chat_model, graph
from app.agent.state import NO_CHAT_MODEL


def run_request(request, draft, mode, post_id, ctx, model=None, max_steps=8) -> dict:
    """Agent 를 한 번 돌려 API 결과 dict 를 돌려준다 (모델을 못 만들면 확인하지 못한 출력 칸을 보고한다)."""
    model_error = NO_CHAT_MODEL
    if model is None:
        try:
            model = chat_model.make_chat_model()
        except Exception as error:
            model_error = str(error) or type(error).__name__
    state = asyncio.run(graph.run_graph(request, draft, mode, post_id, ctx, model, max_steps, model_error=model_error))
    return {
        "run_id": state["run_id"], "intent": state.get("intent"), "route_source": state.get("route_source"),
        "answer": state["answer"], "tools_used": state["tools_used"], "failures": state["failures"],
        "steps": state["steps"], "result": state["result"],
    }
