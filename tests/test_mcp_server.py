import asyncio
import json
from pathlib import Path

import pytest
from langchain_core.messages import ToolMessage
from langchain_mcp_adapters.tools import load_mcp_tools

from app.mcp.client import open_session
from app.mcp.registry import call_tool, context_from_app, list_tools
from tests.fakes import SAMPLE_POSTS, seed_sample_posts


@pytest.fixture
def ctx(app):
    ctx = context_from_app(app)
    seed_sample_posts(ctx.db_path)
    return ctx


def test_server_lists_registry_tools_with_matching_input_fields(ctx):
    async def run():
        async with open_session(ctx) as session:
            return (await session.list_tools()).tools

    tools = asyncio.run(run())
    registry = {tool["name"]: tool for tool in list_tools()}
    assert len(tools) == 5
    assert {tool.name for tool in tools} == registry.keys()
    for tool in tools:
        spec = registry[tool.name]
        schema = spec["input_schema"]
        assert tool.description == spec["description"]
        assert tool.inputSchema["properties"].keys() == schema["properties"].keys()
        assert set(tool.inputSchema.get("required", [])) == set(schema.get("required", []))


def test_get_post_returns_registry_result(ctx):
    args = {"post_id": 1}
    expected = call_tool("get_post", args, ctx)
    assert expected == {"ok": True, "result": SAMPLE_POSTS[0]}

    async def run():
        async with open_session(ctx) as session:
            return await session.call_tool("get_post", args)

    result = asyncio.run(run())
    assert result.isError is False
    assert result.content[0].type == "text"
    assert json.loads(result.content[0].text) == expected


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"post_id": "1"}, "post_id: Input should be a valid integer"),
        ({"post_id": 1, "zz": 2}, "zz: Extra inputs are not permitted"),
        ({"post_id": 2**64}, "post_id: Input should be less than or equal to 9223372036854775807"),
    ],
)
def test_invalid_input_reaches_registry_unchanged(ctx, args, message):
    expected = call_tool("get_post", args, ctx)
    assert expected == {"ok": False, "error": {"code": "invalid_input", "message": message}}

    async def run():
        async with open_session(ctx) as session:
            return await session.call_tool("get_post", args)

    result = asyncio.run(run())
    assert result.isError is True
    assert result.content[0].type == "text"
    assert json.loads(result.content[0].text) == expected


def test_server_logs_default_and_explicit_caller(ctx):
    async def run():
        async with open_session(ctx) as session:
            success = await session.call_tool("get_post", {"post_id": 1})
        async with open_session(ctx, caller="agent") as session:
            failure = await session.call_tool("get_post", {"post_id": "1"})
        assert success.isError is False
        assert failure.isError is True

    asyncio.run(run())
    entries = Path(ctx.tool_log_path).read_text(encoding="utf-8").splitlines()
    calls = [json.loads(entry) for entry in entries]
    assert [(call["caller"], call["tool"], call["error_code"]) for call in calls] == [
        ("mcp", "get_post", None),
        ("agent", "get_post", "invalid_input"),
    ]


def test_langchain_adapter_loads_and_invokes_server_tools(ctx):
    args = {"post_id": 1}
    expected = call_tool("get_post", args, ctx)

    async def run():
        async with open_session(ctx) as session:
            tools = await load_mcp_tools(session)
            assert len(tools) == 5
            by_name = {tool.name: tool for tool in tools}
            assert by_name.keys() == {tool["name"] for tool in list_tools()}
            return await by_name["get_post"].ainvoke({
                "type": "tool_call",
                "id": "call_get_post",
                "name": "get_post",
                "args": args,
            })

    message = asyncio.run(run())
    assert isinstance(message, ToolMessage)
    assert message.tool_call_id == "call_get_post"
    assert message.status == "success"
    assert message.content[0]["type"] == "text"
    assert json.loads(message.content[0]["text"]) == expected
