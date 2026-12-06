"""MCP server that exposes the agent's tool registry over stdio.

The same deterministic tools the in-app agent calls are offered to any MCP client, so an
analyst can use them from their own assistant. The server is generic: it adapts any object
shaped like ``airport_agent.tools.ToolRegistry`` (see ``ToolRegistryLike``), advertising each
tool's pydantic input model as its JSON schema and forwarding calls to ``registry.call``.

Run it:

    uv run python -m airport_agent.mcp_server      # or: uv run airport-agent-mcp, make mcp

Add it to an MCP client. For Claude Desktop, edit ``claude_desktop_config.json``
(Settings > Developer > Edit Config) and use the absolute path of this repository:

    {
      "mcpServers": {
        "airport-agent": {
          "command": "uv",
          "args": ["run", "--directory", "/path/to/repo", "airport-agent-mcp"]
        }
      }
    }

Other clients that launch stdio servers take the same command and arguments. The tools read
the committed data snapshot; only ``live_airport_status`` makes a network call (FAA NAS status).
No API keys are needed.

Built on the low-level ``Server`` of the MCP Python SDK v2
(https://py.sdk.modelcontextprotocol.io/advanced/low-level-server/).
"""

from __future__ import annotations

import importlib
import json
import logging
from collections.abc import Sequence
from typing import Any, Protocol, cast

import anyio
from mcp import stdio_server
from mcp.server import Server, ServerRequestContext
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
    Tool,
)
from pydantic import BaseModel

logger = logging.getLogger(__name__)

SERVER_NAME = "airport-agent"
INSTRUCTIONS = (
    "Deterministic tools for US airport investment analysis, computed from a dated public-data "
    "snapshot (BTS T-100, On-Time, DOT airfare, FAA boardings, OurAirports). Resolve loose airport "
    "or region names first, then call the analysis tools. Quote numbers from tool output only."
)


class ToolLike(Protocol):
    """What the server needs from one tool in the registry."""

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def input_model(self) -> type[BaseModel]: ...


class ToolResultLike(Protocol):
    """What the server needs from ``ToolRegistry.call``'s result."""

    @property
    def ok(self) -> bool: ...

    @property
    def content(self) -> dict[str, Any] | None: ...

    @property
    def error(self) -> str | None: ...


class ToolRegistryLike(Protocol):
    """Structural view of ``airport_agent.tools.ToolRegistry``."""

    def tools(self) -> Sequence[ToolLike]: ...

    def call(self, name: str, arguments_json: str) -> ToolResultLike: ...


def default_registry() -> ToolRegistryLike:
    """Load the app's tool registry (imported lazily so this module has no hard dependency)."""
    tools_module = importlib.import_module("airport_agent.tools")
    return cast(ToolRegistryLike, tools_module.default_registry())


def _error(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(text=message)], is_error=True)


def build_server(registry: ToolRegistryLike) -> Server[Any]:
    """Create an MCP server whose tools are exactly the registry's tools."""

    async def list_tools(
        ctx: ServerRequestContext[Any], params: PaginatedRequestParams | None
    ) -> ListToolsResult:
        return ListToolsResult(
            tools=[
                Tool(
                    name=tool.name,
                    description=tool.description,
                    input_schema=tool.input_model.model_json_schema(),
                )
                for tool in registry.tools()
            ]
        )

    async def call_tool(
        ctx: ServerRequestContext[Any], params: CallToolRequestParams
    ) -> CallToolResult:
        arguments_json = json.dumps(params.arguments or {})
        try:
            # Tools are synchronous (DuckDB queries, one HTTP call); keep the event loop free.
            result = await anyio.to_thread.run_sync(registry.call, params.name, arguments_json)
        except Exception:
            logger.exception("tool %s raised", params.name)
            return _error(f"Tool {params.name!r} failed unexpectedly.")
        if not result.ok:
            return _error(result.error or f"Tool {params.name!r} failed.")
        content = result.content or {}
        return CallToolResult(
            content=[TextContent(text=json.dumps(content, ensure_ascii=False))],
            structured_content=content,
        )

    return Server(
        SERVER_NAME,
        instructions=INSTRUCTIONS,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


async def serve_stdio(registry: ToolRegistryLike) -> None:
    """Serve one MCP connection over this process's stdin and stdout."""
    server = build_server(registry)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    """Entry point for ``airport-agent-mcp`` and ``python -m airport_agent.mcp_server``."""
    # stdout carries the protocol, so logs must go to stderr.
    logging.basicConfig(level=logging.WARNING)
    anyio.run(serve_stdio, default_registry())


if __name__ == "__main__":
    main()
