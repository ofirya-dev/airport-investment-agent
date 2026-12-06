"""The MCP server adapts any tool registry; tested in-process against a fake registry."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import pytest
from mcp import Client
from mcp.types import TextContent
from pydantic import BaseModel, Field

from airport_agent import mcp_server
from airport_agent.mcp_server import build_server


class EchoArgs(BaseModel):
    code: str = Field(description="IATA code")
    limit: int = 5


class FakeTool:
    name = "airport_profile"
    description = "Profile of one airport."
    input_model = EchoArgs


class FakeResult(BaseModel):
    ok: bool
    content: dict[str, Any] | None = None
    error: str | None = None


class FakeRegistry:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def tools(self) -> list[FakeTool]:
        return [FakeTool()]

    def call(self, name: str, arguments_json: str) -> FakeResult:
        self.calls.append((name, arguments_json))
        if name == "boom":
            raise RuntimeError("database is locked")
        if name != "airport_profile":
            return FakeResult(ok=False, error=f"Unknown tool: {name}")
        args = EchoArgs.model_validate_json(arguments_json)
        return FakeResult(ok=True, content={"code": args.code, "limit": args.limit})


def run_with_client(registry: FakeRegistry, body: Callable[[Client], Awaitable[None]]) -> None:
    async def go() -> None:
        async with Client(build_server(registry), raise_exceptions=True) as client:
            await body(client)

    anyio.run(go)


def text_of(content: list[Any]) -> str:
    block = content[0]
    assert isinstance(block, TextContent)
    return block.text


def test_lists_registry_tools_with_json_schema() -> None:
    async def body(client: Client) -> None:
        listed = await client.list_tools()
        assert [t.name for t in listed.tools] == ["airport_profile"]
        tool = listed.tools[0]
        assert tool.description == "Profile of one airport."
        assert tool.input_schema == EchoArgs.model_json_schema()
        assert tool.input_schema["required"] == ["code"]

    run_with_client(FakeRegistry(), body)


def test_call_forwards_arguments_and_returns_json() -> None:
    registry = FakeRegistry()

    async def body(client: Client) -> None:
        result = await client.call_tool("airport_profile", {"code": "LAX"})
        assert not result.is_error
        assert json.loads(text_of(result.content)) == {"code": "LAX", "limit": 5}
        assert result.structured_content == {"code": "LAX", "limit": 5}

    run_with_client(registry, body)
    assert registry.calls == [("airport_profile", '{"code": "LAX"}')]


def test_failed_tool_result_becomes_error_result() -> None:
    async def body(client: Client) -> None:
        result = await client.call_tool("nope", {})
        assert result.is_error
        assert text_of(result.content) == "Unknown tool: nope"

    run_with_client(FakeRegistry(), body)


def test_exception_in_tool_becomes_error_result_without_details() -> None:
    async def body(client: Client) -> None:
        result = await client.call_tool("boom", {})
        assert result.is_error
        assert "database is locked" not in text_of(result.content)

    run_with_client(FakeRegistry(), body)


def test_default_registry_is_loaded_lazily(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = FakeRegistry()

    class FakeModule:
        @staticmethod
        def default_registry() -> FakeRegistry:
            return sentinel

    imported: list[str] = []

    def fake_import(name: str) -> FakeModule:
        imported.append(name)
        return FakeModule()

    monkeypatch.setattr("airport_agent.mcp_server.importlib.import_module", fake_import)
    assert mcp_server.default_registry() is sentinel
    assert imported == ["airport_agent.tools"]
