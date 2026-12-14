import sys
from pathlib import Path

from dotenv import load_dotenv


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.mcp.registry import context_from_env
from app.mcp.server import build_server


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()
    build_server(context_from_env()).run("stdio")


if __name__ == "__main__":
    main()
