"""Typed tools over the deterministic analytics, shared by the chat agent and the MCP server."""

from __future__ import annotations

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.data.faa_status import fetch_status
from airport_agent.tools.base import (
    Tool,
    ToolContext,
    ToolError,
    ToolRegistry,
    ToolResult,
    strict_schema,
)
from airport_agent.tools.catalog import TOOLS

__all__ = [
    "TOOLS",
    "Tool",
    "ToolContext",
    "ToolError",
    "ToolRegistry",
    "ToolResult",
    "default_registry",
    "strict_schema",
]


def default_registry(ctx: ToolContext | None = None) -> ToolRegistry:
    """All tools over the committed snapshot (loaded once here) and the live FAA status feed."""
    if ctx is None:
        ctx = ToolContext(table=KpiTable(Store()), fetch_status=fetch_status)
    return ToolRegistry(list(TOOLS), ctx)
