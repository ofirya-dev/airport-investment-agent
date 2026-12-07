# 0009. Tool exposure: one registry, served to the agent and over MCP

Date: 2026-12-06. Status: accepted.

## Context

Analysts at a client often already use an AI assistant. The deterministic tools are the valuable
part, so they should be usable outside our chat app too, without copying logic.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **Same registry as an MCP server** | ~2 h | Typed inputs and structured outputs; any MCP client can list and call the tools; narrow, auditable surface | One more process and protocol to support |
| CLI / shell tools for agents | ~1 h (CLI exists) | Simple; the CLI already exists | The agent gets shell access; output is text to parse; easy to misuse and hard to audit |
| Agent-only tools (no external access) | 0 h | Nothing extra to maintain | The analytics stay locked inside our chat app |

## Decision

`src/airport_agent/mcp_server.py` serves the same tool registry the agent uses (`make mcp`).
The CLI stays as a human and reviewer interface, not as an agent tool.

## Consequences

- One definition per tool: the description, schema and output are identical in both places.
- A tool change is tested once and reaches both the chat app and MCP clients.
- The MCP server has no auth of its own; it is meant to run locally next to the client.
- Not built (2026-12-07): serving it over Streamable HTTP from the hosted demo. It is outside
  the brief and a shared endpoint needs the organisation's identity (OAuth/SSO), per-user
  limits and an audit log; the tool code would not change, only the transport and the gateway.

## What would change it

A client that does not use MCP-capable assistants (then an OpenAPI description of the same
tools), or remote MCP use, which would need authentication and rate limits like the API.
