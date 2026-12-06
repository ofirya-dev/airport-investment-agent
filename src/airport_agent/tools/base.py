"""Tool plumbing: typed inputs, a registry that never raises, and Responses API schemas.

Every tool takes a pydantic input model and returns a pydantic output model. The registry
validates the model's JSON arguments, runs the tool and wraps the outcome in a ``ToolResult``,
so the agent loop (and the MCP server) can hand any failure back to the model as data.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from airport_agent.analytics.kpis import KpiTable
from airport_agent.data.faa_status import StatusReport

log = logging.getLogger(__name__)

# Floats sent to the model are rounded to this many decimals: percentiles and shares keep
# four digits, which is more than any answer quotes, and the context stays small.
MODEL_FLOAT_DECIMALS = 4


class ToolError(Exception):
    """An expected failure (unknown airport, empty region) with a message meant for the model."""


@dataclass
class ToolContext:
    """What tools may read: the KPI table over the snapshot and the live FAA status fetcher."""

    table: KpiTable
    fetch_status: Callable[[], StatusReport]


@dataclass(frozen=True)
class Tool[A: BaseModel]:
    """One capability exposed to the model."""

    name: str
    description: str
    input_model: type[A]
    handler: Callable[[A, ToolContext], BaseModel]

    def run(self, args: A, ctx: ToolContext) -> BaseModel:
        return self.handler(args, ctx)


class ToolResult(BaseModel):
    ok: bool
    content: dict[str, Any] | None = None
    error: str | None = None

    def model_text(self) -> str:
        """Compact JSON for the model's context: no whitespace, floats rounded."""
        payload: Any = (
            _round_floats(self.content) if self.ok else {"ok": False, "error": self.error}
        )
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def _round_floats(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, MODEL_FLOAT_DECIMALS)
    if isinstance(value, dict):
        return {k: _round_floats(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_round_floats(v) for v in value]
    return value


def strict_schema(model: type[BaseModel]) -> tuple[dict[str, Any], bool]:
    """JSON schema for ``model`` in the form strict function calling accepts.

    Strict mode needs every property listed in ``required`` and ``additionalProperties: false``
    on every object. Optional inputs are therefore modelled as ``X | None = None``, which the
    model fills with ``null``. Returns ``(schema, strict)``; ``strict`` is False when a field
    has a non-null default, because requiring it would change the tool's meaning.
    """
    schema = model.model_json_schema()
    strict = True

    def visit(node: Any) -> None:
        nonlocal strict
        if isinstance(node, dict):
            node.pop("title", None)
            if "default" in node:
                if node["default"] is not None:
                    strict = False
                node.pop("default")
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"])
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(schema)
    return schema, strict


class ToolRegistry:
    def __init__(self, tools: list[Tool[Any]], ctx: ToolContext) -> None:
        names = [t.name for t in tools]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate tool names in {names}")
        self._tools = {t.name: t for t in tools}
        self.ctx = ctx

    def tools(self) -> list[Tool[Any]]:
        return list(self._tools.values())

    def openai_schemas(self) -> list[dict[str, Any]]:
        """Function tool definitions for the Responses API, in a fixed order (cache-friendly)."""
        schemas = []
        for tool in self._tools.values():
            parameters, strict = strict_schema(tool.input_model)
            schemas.append(
                {
                    "type": "function",
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": parameters,
                    "strict": strict,
                }
            )
        return schemas

    def call(self, name: str, arguments_json: str) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(ok=False, error=f"unknown tool {name!r}")
        try:
            args = tool.input_model.model_validate_json(arguments_json or "{}")
        except ValidationError as exc:
            return ToolResult(ok=False, error=f"invalid arguments: {_short_errors(exc)}")
        try:
            output = tool.run(args, self.ctx)
        except ToolError as exc:
            return ToolResult(ok=False, error=str(exc))
        except Exception:  # a tool bug must not end the conversation
            log.exception("tool %s failed", name)
            return ToolResult(ok=False, error=f"{name} failed with an internal error")
        return ToolResult(ok=True, content=output.model_dump(mode="json"))


def _short_errors(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors()[:5]:
        where = ".".join(str(p) for p in err["loc"]) or "arguments"
        parts.append(f"{where}: {err['msg']}")
    return "; ".join(parts)
