# Decisions (appendix to design.md)

Decisions taken 2026-12-06 to 2026-12-08: the choice, every alternative with the reason it lost,
and what would change it. Condensed from the former records (`docs/decisions/0001` to `0012`,
same numbers) and the build plan (`docs/plan.md`). The six design questions are in the appendix.

## 1. Language

**Decision.** Python 3.12 with uv, FastAPI, Pydantic, httpx and DuckDB; ruff, mypy `--strict`
and pytest in one `make check`.
**Alternatives considered.**
- TypeScript (Node): weaker data tooling; percentile and window work takes more code.
- Go: little data tooling; more boilerplate for JSON schemas and analysis.
- Rust: slowest to build and change, with no gain at this data size.

**Why.** The work is mostly data analysis. Python has the best data libraries, Pydantic gives
typed tool schemas, and reviewers read it widely.
**Revisit when.** A client platform uses another language, or Python's runtime cost matters (unlikely).

## 2. LLM provider and orchestration

**Decision.** OpenAI Responses API with an own agent loop (step limit, streaming events, per-turn
trace) behind an `LLMClient` interface. Model `gpt-6.2-sol` at low reasoning effort, set by
`OPENAI_MODEL`. Azure OpenAI exposes the same API and is a configuration change.
**Alternatives considered.**
- OpenAI Agents SDK: extra abstraction; tracing to OpenAI's dashboard; less control of events.
- LangGraph: checkpoints and branching serve long, branching flows this agent does not have.
- LangChain: heavy indirection and frequent API changes for a simple loop.
- Semantic Kernel: suits .NET/Azure shops; its Python SDK is less common and needs more ceremony.
- PydanticAI: another dependency for a loop that fits on a page.
- Anthropic, Amazon Bedrock or local models (build plan): OpenAI had mature strict function calling.
- Other OpenAI models, by BenchLM agentic rank and list price (2026-12-06) and `make eval-models` (2026-12-07 version)
  on the 24 golden cases (2026-12-07):

| Model | Agentic rank | USD per 1M in / out | Cases | Median latency | Run cost |
|---|---|---|---|---|---|
| GPT-6.2 Astra | 2nd | 8 / 40 | 24/24 | 9.1 s | $2.74 |
| **GPT-6.2 Sol** | 7th | 2 / 10 | 24/24 | 6.3 s | $0.64 |
| GPT-6.1 Terra | 9th | 1 / 5 | 24/24 | 5.8 s | $0.30 |
| GPT-6 Luna | 44th | 0.10 / 0.50 | 24/24 | 3.4 s | $0.04 |

**Why.** The loop is short (call the model, run tools, repeat) with no branches or approvals, so it
fits one module. All models pass: Astra costs four times more for no gain; Terra and Luna less margin.
**Revisit when.** Long or multi-agent flows need checkpoints (LangGraph or an orchestrator), or a
client uses a framework. Luna is next once a held-out set and repeat runs show it holds up.

## 3. Agent pattern

**Decision.** Tool calling over typed tools with strict JSON schemas from Pydantic:
`resolve_airports`, `list_region_airports`, `airport_profile`, `rank_airports`,
`compare_congestion`, `long_haul_share`, `unmet_demand`, `live_airport_status`, and
`payback_screen` (added 2026-12-08). The LLM computes no numbers.
**Alternatives considered.**
- Structured-output router (one intent plus slots): multi-step questions need extra routing.
- Text-to-SQL over the snapshot: unreviewed logic; wrong joins look right; caveats hard to attach.

**Why.** Each tool is tested and returns numbers with method, period and caveats, so answers trace
to tool calls and a grounding check can compare numbers.
**Revisit when.** Many ad-hoc questions fall outside the tools: then text-to-SQL over a read-only
view, as a labelled "exploratory" tool never used for the score.

## 4. Data store

**Decision.** DuckDB over a dated Parquet snapshot in `data/snapshot/` (six tables, 3.2 MB), with
a `manifest.json` of source, coverage, row count and SHA-256 per table.
**Alternatives considered.**
- pandas or Polars only: window and join logic is harder to review than SQL.
- SQLite: weak analytics functions (no `regr_slope`, limited windows); binary diffs.
- Postgres: a server to run for a read-only 3 MB dataset; offline tests need a container.

**Why.** The data is small, read-only and refreshed in batch. DuckDB runs windows, joins, the
fare regression and percentiles in-process on committed files, so CLI, agent and evals agree.
**Revisit when.** Many writers or larger data: a warehouse table (Postgres, or S3 Parquet via Athena).

## 5. Data sources

**Decision.** Core: BTS T-100 Segment Summary by origin airport (Socrata API `r495-tyji`) and
BTS Reporting Carrier On-Time Performance (TranStats PREZIP monthly files). Context:
DOT Consumer Airfare Report Table 1a (Socrata `tfrh-tu9e`), FAA Passenger Boarding Data CY2025
(XLSX), OurAirports (CSV). FAA NAS Status (XML API) is the only live call, shown and not scored.
**Alternatives considered.**
- FAA NASR (5010 data): a large bundle behind a script page; OurAirports and On-Time cover it.
- OpenSky Network: ADS-B positions add little; history needs an account.
- US Census API: needs a key; a demand driver to add next.
- FAA ATADS: fresher, but web query reports, not an API.
- TSA throughput: fresher, but web pages and PDFs, hard to ingest reliably.
- OAG / Cirium schedules: the best forward capacity data, but a paid licence.

**Why.** The smallest free, keyless, scriptable set covering growth, capacity, congestion and
constrained supply. Gaps: a three-month lag, no future schedules, no public gate capacity data.
**Revisit when.** A client licence for OAG or Cirium, or Census data to model demand drivers.

## 6. Frontend

**Decision.** Vite + React + TypeScript + Tailwind v4 + shadcn/ui in `web/`, built to static
files that FastAPI serves; answers stream over SSE from `POST /api/chat`.
**Alternatives considered.**
- Next.js: server rendering unused; a second server or a static export to manage.
- SvelteKit: smaller component ecosystem; fewer reviewers know it.
- Plain HTML + JS (the first plan): tables, charts, streaming and the trace panel get messy.
- Streamlit / Chainlit: little control of layout and streaming; harder to host behind our API rules.

**Why.** Analysts need tables, charts, a trace panel and streaming; one origin means no CORS.
**Revisit when.** A client portal in another framework (embed the chat), or a quick internal prototype.

## 7. Voice

**Decision.** `/api/voice/transcribe` uses OpenAI STT (`gpt-transcribe`, replacing the gpt-4o
transcribe models retired on 2027-02-26); the text becomes a chat question. `/api/voice/speak` uses
ElevenLabs TTS (`eleven_v4_turbo`, priced as Flash v2.5), else the browser's `speechSynthesis`.
**Alternatives considered.**
- Browser only (Web Speech API, the first plan): weak outside Chrome; robotic voices.
- OpenAI STT + OpenAI TTS: one vendor, but the voice is weaker than ElevenLabs on long answers.
- OpenAI Realtime API (speech-to-speech): bypasses grounding and trace; higher cost; WebRTC work.

**Why.** Transcription must handle codes ("SFO"); voice gets the same tools, grounding and trace.
**Revisit when.** A hands-free use (in a car, on site) where latency matters most: then Realtime,
with tool calls through the same registry.

## 8. Evaluation

**Decision.** An own harness: `evals/golden.yaml` holds the four brief questions, follow-ups,
out-of-scope and adversarial prompts. `make eval` runs each through the agent and through the same
model with no tools, scores both deterministically and writes `docs/eval-results.md`.
**Alternatives considered.**
- BenchLLM: less widely used; adds little over pytest-style checks.
- promptfoo: a Node tool needing custom assertions for Python ground truth (optional runner).
- OpenAI Evals: ties evaluation to one vendor; ground truth must be uploaded.
- DeepEval: most metrics are LLM-judged; a heavier dependency.
- LLM-as-judge: non-deterministic, costs tokens, fooled by confident text.

**Why.** The truth is a number the analytics compute, so checks are exact (tools, numbers, refusals).
Runs need a key, so they run by hand with dated results, not in CI as the plan first proposed.
**Revisit when.** Many prompt or model variants (promptfoo as a runner over the same checks), or
open-ended answers where a judged rubric is the only option.

**Changed 2026-12-08.** The cross-model harness (`make eval-models`: other OpenAI models, open-weight
models on AWS Bedrock, hosted web search) was removed to keep to the brief; it stays in the
2026-12-07 version (`4b1f05e`), summarised in [evaluation.md](evaluation.md).

## 9. Tool exposure

**Decision.** `mcp_server.py` serves the agent's own tool registry over MCP (stdio, `make mcp`).
The CLI stays a human interface, not an agent tool.
**Alternatives considered.**
- CLI / shell tools for agents: shell access and text to parse; easy to misuse, hard to audit.
- Agent-only tools: the analytics stay locked inside the chat app.
- MCP over Streamable HTTP from the demo (not built): needs OAuth/SSO, per-user limits, audit log.

**Why.** Analysts already use AI assistants; one tested tool definition reaches both, with typed
inputs and a narrow, auditable surface.
**Revisit when.** A client without MCP-capable assistants (then an OpenAPI description of the same
tools), or remote MCP use with authentication and rate limits.

**Changed 2026-12-08.** The MCP server (about 165 lines) was removed: the brief asks for chat, not
tool access for other agents. It stays in `4b1f05e`; restoring it is one adapter file.

## 10. Hosting

**Decision.** One non-root container image. The demo runs on a Lightsail Container Service (nano,
eu-central-1, about USD 7 a month); production is designed for ECS Fargate behind an ALB, keys
from SSM Parameter Store and logs in CloudWatch (`deploy/`, not deployed). Both use an access
code, rate limits, server-issued thread ids and spend caps (OpenAI budget, AWS Budgets alert).
**Alternatives considered.**
- ECS Fargate for the demo: ALB and NAT gateway about USD 25-30 a month (ECS Express Mode).
- AWS App Runner: closed to new customers since 2026-04-30.
- Lambda + API Gateway: SSE streaming and the DuckDB file need workarounds; cold starts.
- PaaS (Render, Fly.io, Railway): another vendor to approve; keys outside the main cloud account.

**Why.** Reviewers may lack an OpenAI key. Lightsail won on cost and setup; its plain environment
variables and no WAF are offset by spend-limited keys and private ECR.
**Revisit when.** Approval to host in a client's cloud; on Azure, Azure Container Apps with
Key Vault and Azure OpenAI. More than one task moves rate limits to the ALB/WAF or a shared store.

## 11. Conversation threads

**Decision.** `ThreadStore` keeps threads and turns in SQLite; `SqliteSessionBackend` saves each
thread's model context behind the `SessionStore` seam, so follow-ups survive a restart (2026-12-07).
Server-issued ids are the only key; localStorage keeps the list; rows are purged after 30 days.
**Alternatives considered.**
- LangGraph with a checkpointer (`SqliteSaver`): a graph rewrite and heavy dependency for storage.
- Browser storage only (localStorage): lost when cleared; the client controls the model's history.
- Postgres or DynamoDB: a database to run and pay for, for a single-instance demo.

**Why.** LangGraph's value is orchestration (pause, branch, resume); this is storage: one class.
**Revisit when.** Multiple instances or a client-set retention policy (a managed database), or
long flows that pause and resume (LangGraph for those, keeping this store for chat history).

## 12. Conversation storage: DynamoDB

**Decision.** With `THREADS_TABLE` set, `airport_agent.dynamo` stores threads and sessions in one
DynamoDB table with a 30-day TTL; SQLite stays the default locally. An IAM user may only
`GetItem`, `PutItem`, `UpdateItem` and `Query` on it; CloudFormation
(`deploy/dynamodb-threads.yaml`) creates both. Deployed on 2026-12-07 with recorded approval.
**Alternatives considered.**
- Postgres (RDS or a Lightsail database): about USD 15 a month and a server for one small table.
- SQLite replicated to S3 (Litestream): still one writer, a sidecar, a restore on every start.
- Keep SQLite until the next deployment: the demo loses every conversation on each update.

**Why.** Lightsail has no persistent disk, so each deployment erased the conversations. DynamoDB
has no server, costs cents a month, purges by TTL and has point-in-time recovery; tested on moto.
**Revisit when.** On ECS Fargate a task role replaces the access key. Rollback: redeploy without
`THREADS_TABLE`, delete the key and stack; teardown also deletes the Lightsail service and ECR repository.

## Considered in the build plan and not used

The build plan (2026-12-06) ran in phases, each ending with a green `make check` (CI on GitHub
Actions, Conventional Commits; hand-computed fixtures and a scripted fake LLM). It also considered:
- RAG: a later tool over master plans, FAA capital programme documents and news.
- Min-max normalisation within the comparison set (two airports give 0 or 1) and hub-class peer
  groups from FAA boardings: replaced by national percentiles.
- Revenue-uplift indicator from an assumed revenue per enplanement: became `payback_screen`.
- An Anthropic adapter first (OpenAI chosen, section 2); temperature 0 (sent only when set);
  Secrets Manager (SSM Parameter Store, SecureString, instead).
- Not built: an AI gateway (per-tenant limits, model routing, cost tracking), a queue for nightly
  scoring, an orchestrator for long flows, OpenTelemetry traces; route-level data, a gate
  inventory, FAA capacity benchmarks, user auth.

## Appendix: design questions

Six questions beyond the brief, moved here from design.md unchanged.

| Question | Short answer | Detail |
|---|---|---|
| MCP or a CLI as the agents' interface? | One typed tool registry: the agent calls it in process, the CLI serves people. For other agents, MCP over the same registry rather than a shell; a stdio MCP server was built and left out of this version, since the brief asks for chat. | [§9](#9-tool-exposure) |
| LangChain or LangGraph? | Neither: a 265-line loop is enough for one model, nine tools and short turns. LangGraph once a flow must branch, wait for a human or resume after a crash. | [§2](#2-llm-provider-and-orchestration) |
| RAG? | Not for numbers, which come from SQL; one more tool over master plans. | [design-details F](design-details.md#f-if-rag-were-added-not-built) |
| Many services and agents on shared models? | An AI gateway with per-team quotas, queues for batch work, deploys gated on evals. | [design-details G](design-details.md#g-scaling-out-not-built) |
| Which AI engineering practices? | Strict tool schemas, a grounding check, deterministic evals against a no-tools baseline, per-turn traces, a cacheable prompt, context trimming. | [design §3](design.md#3-where-ai-is-used-and-where-it-is-not) |
| Dockerfile or ECS task definition? | The Dockerfile builds the image; the task definition says how it runs (CPU, memory, secrets, IAM role, health check). | [§10](#10-hosting), [deploy/](../deploy/README.md) |
