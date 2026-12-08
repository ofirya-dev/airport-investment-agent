# Setup and running

How to run every part of the project. The [README](../README.md) has the short version.

Requires [uv](https://docs.astral.sh/uv/) and GNU Make. The chat app also needs Node.js to build
the frontend.

## 1. Deterministic CLI (no API key, no network)

It answers from the committed data snapshot:

```bash
make install
uv run airport-agent brief                       # the brief's four questions
uv run airport-agent rank --region new-england   # add --weights growth=0.4,scale=0.3,...
uv run airport-agent congestion LAX SNA
uv run airport-agent long-haul ANC --threshold 3000
uv run airport-agent unmet-demand SFO --target-load-factor 0.85
```

Add `--json` for machine-readable output.

## 2. Chat app

Copy `.env.example` to `.env` and set `OPENAI_API_KEY` and `OPENAI_MODEL`
(developed and tested with `gpt-6.2-sol`, December 2026). Optional: `ELEVENLABS_API_KEY` and
`ELEVENLABS_VOICE_ID` for spoken answers, `APP_ACCESS_CODE` to require a code. Then:

```bash
make web                     # build the frontend into web/dist
make serve                   # FastAPI + chat UI on http://localhost:8000
uv run airport-agent chat    # or talk to the agent in the terminal
```

Without the ElevenLabs keys, spoken answers use the browser's voice.


Each answer shows the tool results as tables and charts built from tool output, not from the
model's text, plus a trace of the tool calls, tokens, latency and cost, and the grounding check:
a warning appears if the answer contains a number no tool returned.

## 3. Docker

```bash
docker build -t airport-agent .
docker run --rm -p 8000:8000 --env-file .env airport-agent
```

## 4. MCP (not in this version)

The 2026-12-07 version also served the nine tools to MCP clients over stdio
(`airport-agent-mcp`, about 165 lines over the same tool registry). It was removed here to keep
the scope to what the brief asks for; the reasoning, and why MCP over HTTP would need real
identity, per-user rate limits and an audit log, is in [decisions §9](decisions.md#9-tool-exposure).

## Project layout

```
data/snapshot/       committed Parquet snapshot + provenance manifest
src/airport_agent/   data ingestion, analytics, tools, agent, API, evals
web/                 React chat frontend
evals/               golden question set
deploy/              ECS task definition (production design; the demo runs on Lightsail, decisions §10)
tests/               test suite
docs/                design, decisions, plan, eval results
```
