import json
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent
from pydantic import Field

from . import registry
from .tools import DRAFT_BODY_MAX_LENGTH, DRAFT_TITLE_MAX_LENGTH, MAX_POST_ID, TAG_MAX_LENGTH


class BoardMCP(FastMCP):
    def __init__(self, ctx: registry.ToolContext, caller: str = "mcp") -> None:
        super().__init__("Board MCP", log_level="WARNING")
        self._tool_ctx = ctx
        self._tool_caller = caller

    async def call_tool(self, name: str, arguments: dict) -> CallToolResult:
        # Route the original arguments through the registry's strict validation.
        result = registry.call_tool(name, arguments, self._tool_ctx, caller=self._tool_caller)
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
            isError=not result["ok"],
        )


def build_server(ctx: registry.ToolContext, caller: str = "mcp") -> BoardMCP:
    server = BoardMCP(ctx, caller)
    descriptions = {tool["name"]: tool["description"] for tool in registry.list_tools()}

    @server.tool(name="search_posts", description=descriptions["search_posts"], structured_output=False)
    def search_posts(
        keyword: Annotated[str | None, Field(max_length=100)] = None,
        tag: Annotated[str | None, Field(max_length=TAG_MAX_LENGTH)] = None,
        since: str | None = None,
        until: str | None = None,
        limit: Annotated[int, Field(ge=1, le=20)] = 10,
    ) -> dict:
        return registry.call_tool("search_posts", {
            "keyword": keyword, "tag": tag, "since": since, "until": until, "limit": limit,
        }, ctx, caller=caller)

    @server.tool(name="get_post", description=descriptions["get_post"], structured_output=False)
    def get_post(post_id: Annotated[int, Field(ge=1, le=MAX_POST_ID)]) -> dict:
        return registry.call_tool("get_post", {"post_id": post_id}, ctx, caller=caller)

    @server.tool(name="summarize_thread", description=descriptions["summarize_thread"], structured_output=False)
    def summarize_thread(post_id: Annotated[int, Field(ge=1, le=MAX_POST_ID)]) -> dict:
        return registry.call_tool("summarize_thread", {"post_id": post_id}, ctx, caller=caller)

    @server.tool(name="suggest_tags", description=descriptions["suggest_tags"], structured_output=False)
    def suggest_tags(
        body: Annotated[str, Field(max_length=DRAFT_BODY_MAX_LENGTH)],
        title: Annotated[str | None, Field(max_length=DRAFT_TITLE_MAX_LENGTH)] = None,
        limit: Annotated[int, Field(ge=1, le=10)] = 5,
    ) -> dict:
        return registry.call_tool("suggest_tags", {"title": title, "body": body, "limit": limit}, ctx, caller=caller)

    @server.tool(name="detect_duplicate", description=descriptions["detect_duplicate"], structured_output=False)
    def detect_duplicate(
        body: Annotated[str, Field(max_length=DRAFT_BODY_MAX_LENGTH)],
        title: Annotated[str | None, Field(max_length=DRAFT_TITLE_MAX_LENGTH)] = None,
        k: Annotated[int, Field(ge=1, le=10)] = 5,
    ) -> dict:
        return registry.call_tool("detect_duplicate", {"title": title, "body": body, "k": k}, ctx, caller=caller)

    return server
