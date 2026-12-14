from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp import ClientSession
from mcp.shared.memory import create_connected_server_and_client_session

from .registry import ToolContext
from .server import build_server


@asynccontextmanager
async def open_session(ctx: ToolContext, caller: str = "mcp") -> AsyncIterator[ClientSession]:
    server = build_server(ctx, caller)
    async with create_connected_server_and_client_session(server._mcp_server) as session:
        yield session
