# 0006. Frontend: Vite + React + shadcn/ui

Date: 2026-12-06. Status: accepted.

## Context

The brief asks for a chat interface. Analysts need more than text: tables and charts from tool
output, a trace of how the answer was built, and streaming so long answers do not feel stuck.
The backend is Python (ADR 0001) and serves the API.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **Vite + React + TypeScript + Tailwind + shadcn/ui** | ~5 h | Static build served by FastAPI, one process; accessible components; full control of the trace panel and charts | A second toolchain (Node) |
| Next.js | ~6 h | Routing, server rendering | Server features unused; a second server or a static export to manage |
| SvelteKit | ~5 h | Small bundles, simple components | Smaller component ecosystem; fewer reviewers know it |
| Plain HTML + JS | ~3 h | No build step | Tables, charts, streaming state and the trace panel get messy fast |
| Streamlit / Chainlit | ~2 h | Fastest in Python | Limited control of layout and streaming events; looks like a prototype; harder to host behind our own API rules |

## Decision

Vite + React + TypeScript + Tailwind v4 + shadcn/ui in `web/`. `npm run build` writes
`web/dist`, which FastAPI serves at `/`. Answers stream over SSE from `POST /api/chat`.

## Consequences

- One container and one origin in production: no CORS, one access-code check.
- The UI renders the same typed events the agent emits, so the trace panel shows real tool calls.
- Reviewers who only want numbers can skip the UI and use the CLI.

## What would change it

A client portal in another framework (embed the chat as a component), or a quick internal
prototype where Streamlit's speed matters more than control.
