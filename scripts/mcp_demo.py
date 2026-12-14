import asyncio
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def demo() -> None:
    env_names = (
        "DATABASE_PATH",
        "RAG_INDEX_PATH",
        "TOOL_LOG_PATH",
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "GEMINI_EMBED_MODEL",
    )
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).resolve().with_name("mcp_server.py"))],
        env={name: os.environ[name] for name in env_names if name in os.environ},
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
        print("도구 목록")
        for tool in tools:
            print(f"- {tool.name}: {tool.description}")

        for name, args in (
            ("search_posts", {"keyword": "RAG"}),
            ("get_post", {"post_id": 1}),
            ("get_post", {"post_id": "x"}),
        ):
            result = await session.call_tool(name, args)
            print(f"\n{name} {json.dumps(args, ensure_ascii=False)}")
            print(result.content[0].text)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()
    asyncio.run(demo())


if __name__ == "__main__":
    main()
