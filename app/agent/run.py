import asyncio

from app.agent import chat_model, graph


def run_request(request, draft, mode, post_id, ctx, model=None, max_steps=6) -> dict:
    """Agent 를 한 번 돌려 API 결과 dict 를 돌려준다 (모델을 못 만들면 규칙으로 끝낸다)."""
    if model is None:
        try:
            model = chat_model.make_chat_model()
        except Exception:
            model = None
    state = asyncio.run(graph.run_graph(request, draft, mode, post_id, ctx, model, max_steps))
    return {
        "run_id": state["run_id"], "intent": state.get("intent"), "route_source": state.get("route_source"),
        "answer": state["answer"], "tools_used": state["tools_used"], "failures": state["failures"],
        "steps": state["steps"], "result": state["result"],
    }
