import sys
from pathlib import Path

from dotenv import load_dotenv


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent.graph import build_graph
from app.mcp.registry import context_from_env


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()
    graph = build_graph([], None, context_from_env())
    print(graph.get_graph().draw_mermaid())


if __name__ == "__main__":
    main()
