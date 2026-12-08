# Decisions (appendix to design.md)

These are the decisions taken while building the agent, dated 2026-12-06 to 2026-12-08. Each
records the choice, every alternative considered with the reason it was not taken, and what
would change it. This file condenses the former decision records (`docs/decisions/0001` to
`0012`) and the build plan (`docs/plan.md`); section numbers match the old record numbers.

## 1. Language

**Decision.** Python 3.12 with uv, FastAPI, Pydantic, httpx and DuckDB; ruff, mypy `--strict`
and pytest in one `make check`.

**Alternatives considered.**
- TypeScript (Node): weaker data tooling; percentile and window work takes more code.
- Go: little data tooling; more boilerplate for JSON schemas and analysis.
- Rust: slowest to build and change, with no gain at this data size.

**Why.** The work is mostly data analysis. Python has the best data libraries, Pydantic gives
typed tool schemas, and reviewers read it widely.

**Revisit when.** A client platform has standardised on another language, or request volume makes
Python's runtime cost matter (unlikely: the LLM call dominates latency).

## 2. LLM provider and orchestration

**Decision.** OpenAI Responses API with an own agent loop (step limit, streaming events, per-turn
trace) behind an `LLMClient` interface. Model `gpt-6.2-sol` at low reasoning effort, set by
`OPENAI_MODEL`. Azure OpenAI exposes the same API and is a configuration change.

**Alternatives considered.**
- OpenAI Agents SDK: extra abstraction; tracing goes to OpenAI's dashboard by default; less
  control over the event format.
- LangGraph: checkpoints and branching serve long, branching flows this agent does not have.
- LangChain: heavy indirection and frequent API changes for a simple loop.
- Semantic Kernel: suits .NET/Azure shops; its Python SDK is less common and needs more ceremony.
- PydanticAI: another dependency for a loop that fits on a page.
- Anthropic, Amazon Bedrock or local models (build plan): OpenAI was chosen for mature function
  calling with strict structured outputs.
- Other OpenAI models, by BenchLM agentic rank and list price (2026-12-06) and `make eval-models` (2026-12-07 version)
  on the 24 golden cases (2026-12-07):

| Model | Agentic rank | USD per 1M in / out | Cases | Median latency | Run cost |
|---|---|---|---|---|---|
| GPT-6.2 Astra | 2nd | 8 / 40 | 24/24 | 9.1 s | $2.74 |
| **GPT-6.2 Sol** | 7th | 2 / 10 | 24/24 | 6.3 s | $0.64 |
| GPT-6.1 Terra | 9th | 1 / 5 | 24/24 | 5.8 s | $0.30 |
| GPT-6 Luna | 44th | 0.10 / 0.50 | 24/24 | 3.4 s | $0.04 |

**Why.** The loop is short (call the model, run tools, repeat) with no branches or mid-flow
approvals, so it fits in one readable module. All models pass every case: Astra costs four times
more for no measured gain; Terra and Luna leave less margin.

**Revisit when.** Long-running or multi-agent flows need checkpoints (then LangGraph or an
orchestrator), or a client has standardised on a framework. Luna is the first model to switch to
once a held-out set and repeat runs show it holds up.

## 3. Agent pattern

**Decision.** Tool calling over typed tools with strict JSON schemas from Pydantic:
`resolve_airports`, `list_region_airports`, `airport_profile`, `rank_airports`,
`compare_congestion`, `long_haul_share`, `unmet_demand`, `live_airport_status`, and
`payback_screen` (added 2026-12-08). The LLM computes no numbers.

**Alternatives considered.**
- Structured-output router (one intent plus slots): multi-step questions and follow-ups need
  extra routing logic.
- Text-to-SQL over the snapshot: unreviewed generated logic; wrong joins look like right answers;
  caveats are hard to attach; risky to expose.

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

**Revisit when.** Many users write data, or route-level data at a larger size: then a warehouse
table (Postgres, or Parquet on S3 queried by Athena or DuckDB) fed by a scheduled job.

## 5. Data sources

**Decision.** Core: BTS T-100 Segment Summary by origin airport (Socrata API `r495-tyji`) and
BTS Reporting Carrier On-Time Performance (TranStats PREZIP monthly files). Context:
DOT Consumer Airfare Report Table 1a (Socrata `tfrh-tu9e`), FAA Passenger Boarding Data CY2025
(XLSX), OurAirports (CSV). FAA NAS Status (XML API) is the only live call, shown and not scored.

**Alternatives considered.**
- FAA NASR (5010 data): a large bundle behind a script-rendered page; OurAirports covers runways
  and On-Time covers operations.
- OpenSky Network: ADS-B positions add little; history needs an account.
- US Census API: needs a key; a demand driver to add next.
- FAA ATADS: fresher, but web query reports, not an API.
- TSA throughput: fresher, but web pages and PDFs, hard to ingest reliably.
- OAG / Cirium schedules: the best forward capacity data, but a paid licence.

**Why.** No single public source covers growth, capacity, congestion and constrained supply; this
is the smallest free, keyless, scriptable set that does. Stated gaps: a three-month lag, no future
schedules, no public gate capacity data.

**Revisit when.** A client licence for OAG or Cirium, route-level T-100, or Census data to model
demand drivers.

## 6. Frontend

**Decision.** Vite + React + TypeScript + Tailwind v4 + shadcn/ui in `web/`, built to static
files that FastAPI serves; answers stream over SSE from `POST /api/chat`.

**Alternatives considered.**
- Next.js: server rendering unused; a second server or a static export to manage.
- SvelteKit: smaller component ecosystem; fewer reviewers know it.
- Plain HTML + JS (the first plan): tables, charts, streaming and the trace panel get messy.
- Streamlit / Chainlit: little control of layout and streaming; looks like a prototype; harder to
  host behind our own API rules.

**Why.** Analysts need tables, charts, a trace panel and streaming; one origin means no CORS.

**Revisit when.** A client portal in another framework (embed the chat as a component), or an
internal prototype where Streamlit's speed matters more than control.

## 7. Voice

**Decision.** `/api/voice/transcribe` uses OpenAI STT (`gpt-transcribe`, replacing the gpt-4o
transcribe models retired on 2027-02-26) and the text becomes a normal chat question.
`/api/voice/speak` uses ElevenLabs TTS (`eleven_v4_turbo`, priced as Flash v2.5); without its key
the UI uses the browser's `speechSynthesis`. Per-client and daily limits cap cost.

**Alternatives considered.**
- Browser only (Web Speech API, the first plan): recognition varies by browser (weak outside
  Chrome); robotic voices.
- OpenAI STT + OpenAI TTS: one vendor, but the voice is weaker than ElevenLabs on long answers.
- OpenAI Realtime API (speech-to-speech): bypasses the text pipeline, so the grounding check and
  trace are harder; higher cost; WebRTC work.

**Why.** Transcription must handle codes such as "SFO", and voice questions get the same tools,
grounding and trace as typed ones.

**Revisit when.** A hands-free use (in a car, on site) where latency matters most: then Realtime,
with tool calls through the same registry.

## 8. Evaluation

**Decision.** An own harness: `evals/golden.yaml` holds the four brief questions, follow-ups,
out-of-scope and adversarial prompts. `make eval` runs each through the agent and through the same
model with no tools, scores both deterministically and writes `docs/eval-results.md`.

**Alternatives considered.**
- BenchLLM: less widely used; adds little over pytest-style checks.
- promptfoo: a Node tool needing custom assertions for Python ground truth (the plan kept it as
  an optional runner).
- OpenAI Evals: ties evaluation to one vendor; ground truth must be uploaded.
- DeepEval: most metrics are LLM-judged; a heavier dependency.
- LLM-as-judge: non-deterministic, costs tokens, fooled by confident text.

**Why.** The truth is a number the analytics already compute, so checks are exact: right tools,
numbers within tolerance, no unsupported numbers, refusals. Runs need a key, so they run by hand
with dated results, not in CI against a recorded model as the plan first proposed.

**Revisit when.** Many prompt or model variants (promptfoo as a runner over the same checks), or
open-ended answers where a judged rubric is the only option.

**Changed 2026-12-08.** The 2026-12-07 version also ran the golden set across other OpenAI models,
open-weight models on AWS Bedrock and models with hosted web search (`make eval-models`). That
harness was removed to keep the scope to the brief; its results and code stay in that version
(`4b1f05e`), summarised in [evaluation.md](evaluation.md).

## 9. Tool exposure

**Decision.** `mcp_server.py` serves the agent's own tool registry over MCP (stdio, `make mcp`).
The CLI stays a human interface, not an agent tool.

**Alternatives considered.**
- CLI / shell tools for agents: shell access and text to parse; easy to misuse, hard to audit.
- Agent-only tools: the analytics stay locked inside the chat app.
- MCP over Streamable HTTP from the demo (not built): needs OAuth/SSO, per-user limits and an
  audit log.

**Why.** Analysts already use AI assistants; one tested tool definition reaches both, with typed
inputs and a narrow, auditable surface.

**Revisit when.** A client without MCP-capable assistants (then an OpenAPI description of the same
tools), or remote MCP use with authentication and rate limits.

**Changed 2026-12-08.** The MCP server (about 165 lines over the same tool registry) was removed
to keep the scope to the brief, which asks for a chat interface, not tool access for other
agents. It stays in the 2026-12-07 version (`4b1f05e`); the tool registry it wrapped is
unchanged, so restoring it is one adapter file.

## 10. Hosting

**Decision.** One non-root container image. The demo runs on a Lightsail Container Service (nano,
eu-central-1, about USD 7 a month); production is designed for ECS Fargate behind an ALB, keys
from SSM Parameter Store and logs in CloudWatch (`deploy/`, not deployed). Both use an access
code, rate limits, server-issued thread ids and spend caps (OpenAI budget, AWS Budgets alert).

**Alternatives considered.**
- ECS Fargate for the demo: the ALB and NAT gateway cost about USD 25-30 a month
  (ECS Express Mode), and more setup.
- AWS App Runner: closed to new customers since 2026-04-30.
- Lambda + API Gateway: SSE streaming and the DuckDB file need workarounds; cold starts.
- PaaS (Render, Fly.io, Railway): another vendor to approve; keys outside the main cloud account.

**Why.** Reviewers may lack an OpenAI key. Lightsail won on cost and setup time; its plain
environment variables and lack of a WAF are offset by spend-limited keys and private ECR.

**Revisit when.** Approval to host in a client's cloud; on Azure, Azure Container Apps with
Key Vault and Azure OpenAI. More than one task moves rate limits to the ALB/WAF or a shared store.

## 11. Conversation threads

**Decision.** `ThreadStore` keeps threads and turns in SQLite, and `SqliteSessionBackend` saves
each thread's model context behind the existing `SessionStore` seam, so follow-ups survive a
restart (2026-12-07). Server-issued ids are the only key; the browser keeps its list in
localStorage. Rows are kept 30 days after last activity, then purged.

**Alternatives considered.**
- LangGraph with a checkpointer (`SqliteSaver`): rewrites the loop as a graph for a storage need;
  a heavy dependency.
- Browser storage only (localStorage): lost when cleared, and the client would control what the
  model believes was said.
- Postgres or DynamoDB: a database to run and pay for, for a single-instance demo.

**Why.** LangGraph's value is orchestration (pause, branch, resume); keeping a conversation is a
storage problem, so a backend class is enough.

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

**Revisit when.** No trigger stated; on ECS Fargate a task role replaces the access key. Rollback:
redeploy without `THREADS_TABLE`, then delete the key and the stack. Teardown also deletes the
Lightsail service and the ECR repository.

## Considered in the build plan and not used

The build plan (2026-12-06) ran in phases, each ending with a green `make check` (CI on GitHub
Actions, Conventional Commits; tests on hand-computed fixtures and a scripted fake LLM). It also
considered:

- RAG: the questions are about structured statistics; it fits a later tool over master plans,
  FAA capital programme documents and news.
- Min-max normalisation within the comparison set: over two airports every KPI becomes 0 or 1;
  replaced by national percentiles.
- Hub-class peer groups from FAA boardings: percentiles keep one meaning in every question.
- Revenue-uplift indicator from an assumed revenue per enplanement: became `payback_screen`,
  shown beside the score, not blended in.
- An Anthropic adapter first: OpenAI was chosen (section 2).
- Temperature 0: current reasoning models reject it, so it is sent only when set.
- Secrets Manager: SSM Parameter Store (SecureString) is used instead.
- Scaling ideas, not built: an AI gateway (per-tenant limits, model routing, cost tracking), a
  queue for nightly scoring of every US airport, an orchestrator once flows run long, and
  OpenTelemetry traces per run.
- Next steps, not built: route-level data, a gate inventory, FAA capacity benchmarks, user auth.
