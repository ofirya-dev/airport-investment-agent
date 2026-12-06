# 0001. Language: Python

Date: 2026-12-06. Status: accepted.

## Context

The brief names no language. The work is mostly data ingestion and analysis (joins, windows,
percentiles), plus a small API and an LLM loop. Reviewers must be able to read and run it quickly.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **Python 3.12** (uv, FastAPI, Pydantic, DuckDB) | ~1 day | Best data libraries; Pydantic gives typed tool schemas for free; widely read by data and ML reviewers | Slower runtime; typing is optional, so it needs mypy strict to stay honest |
| TypeScript (Node) | ~1.5 days | One language with the frontend; strong types; good OpenAI SDK | Weaker data tooling; percentile and window work is more code |
| Go | ~2 days | Fast, single binary, simple deploys | Little data tooling; more boilerplate for JSON schemas and analysis |
| Rust | ~3 days | Fast and safe | Slowest to build and change; no gain at this data size |

## Decision

Python 3.12, managed with uv, checked with ruff, mypy `--strict` and pytest in one `make check`.

## Consequences

- The analytics, tools, API, evals and MCP server share one codebase and one set of types.
- The frontend is TypeScript anyway (ADR 0006), so the repo has two languages.

## What would change it

A client platform standardised on another language, or a need for very high request volume
where Python's runtime cost matters (unlikely: the LLM call dominates latency).
