import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv()
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
os.environ["AGENT_LOG_PATH"] = str(out / "agent_runs.jsonl")
os.environ["TOOL_LOG_PATH"] = str(out / "tool_calls.jsonl")
from langchain_core.messages import AIMessage
from app.agent import chat_model, graph
from app.mcp.registry import context_from_env

real = chat_model.make_chat_model()

class Bound:
    def __init__(self, inner, state): self.inner, self.state = inner, state
    async def ainvoke(self, messages):
        self.state["n"] += 1
        if self.state["n"] == 1:
            return AIMessage(content="끝")  # 강제로 tool 없이 끝냄 -> 다시 알림 경로
        self.state["inputs"].append([type(m).__name__ for m in messages])
        return await self.inner.ainvoke(messages)

class Wrapper:
    def __init__(self): self.s = {"n": 0, "inputs": []}
    def bind_tools(self, tools, **kw): return Bound(real.bind_tools(tools, **kw), self.s)
    def with_structured_output(self, *a, **kw): return real.with_structured_output(*a, **kw)

w = Wrapper()
state = asyncio.run(graph.run_graph("RAG 청크 나누는 방법을 설명한 글을 찾아줘", None, None, None, context_from_env(), w))
row = {"case": "reminder_probe", "intent": state.get("intent"), "tools_used": state["tools_used"],
       "steps": [{k: s[k] for k in ("tool", "ok", "summary")} for s in state["steps"]],
       "failures": state["failures"], "iterations": state["iterations"], "reminded": state["reminded"],
       "real_gemini_input_message_types": w.s["inputs"]}
(out / "summary.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps({k: row[k] for k in ("intent", "tools_used", "failures", "iterations", "reminded", "real_gemini_input_message_types")}, ensure_ascii=False))
