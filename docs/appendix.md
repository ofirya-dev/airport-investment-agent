# Appendix to design.md

Date: 2026-12-08. Detail for [design.md](design.md): design details A to E; decisions 1 to 12, taken 2026-12-06 to
2026-12-08 (from the former records `docs/decisions/0001` to `0012` and the build plan `docs/plan.md`); six
[engineering choices](#engineering-choices-behind-this-build); [what I'd do next](#j-what-id-do-next). Numbers are from
the snapshot built 2026-12-07 (T-100 2025-09 to 2026-08, On-Time 2025-10 to 2026-09, DOT airfare 2025-Q2 to 2026-Q1);
`uv run airport-agent brief` reproduces them.

## A. Data flow and runtime
```mermaid
flowchart LR
    Ingestion["Ingestion (batch, make refresh)<br/>BTS T-100 API, BTS On-Time files,<br/>DOT airfare API, FAA boardings XLSX,<br/>OurAirports CSV"]
    SNAP[("data/snapshot<br/>Parquet + manifest.json")]
    AN["Analytics (DuckDB SQL + Python)<br/>KPIs, score, congestion,<br/>long-haul, unmet demand"]
    CLI[CLI: airport-agent]
    TOOLS["Tool registry<br/>9 typed tools"]
    FAA[FAA NAS Status API<br/>live, shown not scored]
    LOOP["Agent loop<br/>OpenAI tool calling<br/>+ grounding check + trace"]
    API["FastAPI<br/>SSE /api/chat, voice"]
    UI["Web chat<br/>Vite + React"]
    Ingestion --> SNAP
    SNAP --> AN
    AN --> CLI
    AN --> TOOLS
    FAA --> TOOLS
    TOOLS --> LOOP
    LOOP --> API
    API --> UI
```

- **Ingestion** (`make refresh`, about 400 MB): BTS T-100 and DOT fares via Socrata APIs; On-Time (route-month rows),
  FAA boardings and OurAirports as files; six Parquet files (3,222,445 bytes; 3,225,659 with `manifest.json`).
- **Tools** ([§3](#3-agent-pattern)): floats rounded to four decimals; long lists as a count plus a sample; errors
  returned to the model as data. FAA hub class is shown, not used in percentiles.
- **Agent loop** (`agent/core.py`, 265 lines): parallel tool calls run before the next step; events are tool call, tool
  result, reasoning summary, text delta, final (grounding result and trace) and error. Logs carry counts, not user text.
- **Bounds:** 8 model steps a turn (the last with `tool_choice="none"`); 4,000 characters a message (2,000 via the web
  API); `store=False` (the provider keeps no conversation state beyond its standard abuse-monitoring retention). Past
  120,000 characters the oldest tool outputs become a marker, then the oldest turns go (at
  most 20). Threads are purged after 30 idle days (SQLite at startup and every 100 new threads; DynamoDB by TTL).
- **API and UI:** optional access code on `/api` routes except health, plus a reviewer code; 20 requests a minute per
  client; voice 6 a minute and a daily budget (20,000 spoken characters, 200 transcriptions). Limits, busy lock and
  session cache live in one process.

## A2. Deployed demo: services and data stores
Hosted demo only, beyond the brief; nothing here is needed to answer its questions. Browser -> Lightsail container service (HTTPS,
`X-Access-Code`) -> one image from ECR (FastAPI and uvicorn, the agent loop, the snapshot read with DuckDB) -> one
DynamoDB table for threads (title, turns, access label) and session context ([§12](#12-conversation-storage-dynamodb));
each code sees only its threads. OpenAI, ElevenLabs and AWS keys and access codes are container environment variables;
the AWS key's IAM user is limited to that table (`deploy/iam-task-role-policy.json`). External calls: OpenAI (Responses
API, `store=false`; speech to text), FAA NAS Status, ElevenLabs for read-aloud; BTS and DOT only in `make refresh`.

## B. KPI formulas
The five KPIs and weights are in [design.md §1](design.md#1-scoring-methodology); the detail it leaves out:
- **Scale** counts T12M passengers departing on all carriers, cargo carriers included. **Growth** needs all 12 prior
  months.
- **Airfield intensity** = T12M departures / open hard-surface runways (OurAirports); all open runways if none is hard.
  Hard means a surface code in a fixed list (ASP, CON, PEM, BIT, ASPH, CONC, ASPHALT, CONCRETE), matched exactly.
- **Pricing power** = passenger-weighted mean, over every DOT market the airport is an end of, of (market fare /
  expected fare) - 1. Expected fare comes from one national fit, ln(fare) = a + b ln(distance), over all markets.

A KPI's percentile uses the universe airports that have it. DOT fare data covers 144 of the 228 universe airports, so
the other 84 (ORH in New England; ANC) get the neutral 0.5 for pricing. The congestion index averages only the
indicators an airport has: HVN, ILG and LAL have no On-Time data, so theirs rests on the two T-100 indicators.
Percentiles are national: min-max within the airports compared (the first draft) makes every KPI 0 or 1 for two
airports; a national percentile reads as "higher than X% of comparable US airports" in every question.

## B2. Score details: missing data, robustness, feasibility
- **Missing data and flags.** Median fill, bounds and the 80% coverage cut are in
  [design.md §1](design.md#1-scoring-methodology). Airports under 100,000 passengers are excluded. Under 30 passengers
  per departure is flagged, as freighters or small aircraft inflate departure measures (ACK, 13.0; ANC, at 31.9, is just
  above).
- **Robustness and near ties.** Each weight moves by ±10 points (renormalised): ten variants. New England's BGR 65.7,
  BOS 64.0 and PWM 63.6 are a near tie: the order changes in 8 of 10 variants (first place BGR 6, BOS 3, PWM 1; variants
  in [C](#c-the-briefs-four-questions-worked)), the set in none. The prompt forbids calling the order stable (no eval
  case checks it yet).
- **Feasibility screen, beside the score.** The rules are in [design.md §1](design.md#1-scoring-methodology). Statuses:
  *investigate_terminal_expansion*, *potential_airfield_constraint*, *weak_demand_signal* (load factor below the 75th
  percentile and not both growth and fare premium high) and *insufficient_evidence* (fewer than two airfield signals, or
  no load factor). Missing data never reads as favourable; the score stays unchanged.
- **What the numbers can and cannot say.** T-100 counts departing passengers, about half an airport's published total:
  comparisons hold, totals look low. Load factor shows full flown seats, not full gates, and can mean airlines holding
  capacity back; the headroom deficit is a proxy, not an estimate or a lower bound of rejected demand; a fare premium can reflect weak competition; runway count is not
  capacity. The "why" readings are fixed text by percentile: a hypothesis, not a measured cause.

## C. The brief's four questions, worked
**1. New England, terminal expansion.** Answer order ([design.md §1](design.md#1-scoring-methodology)): PWM, BDL, BTV,
BOS, HVN, then BGR and the rest. Ten airports qualify; 47 smaller ones are excluded. Scores and component percentiles:

| # | Airport | Score | Growth | Utilisation | Scale | Pricing | Airfield |
|---|---|---|---|---|---|---|---|
| 1 | BGR Bangor | 65.7 | 95% | 72% | 37% | 43% | 55% |
| 2 | BOS Boston | 64.0 | 28% | 81% | 93% | 51% | 90% |
| 3 | PWM Portland | 63.6 | 43% | 88% | 59% | 76% | 58% |
| 4 | BDL Hartford | 56.1 | 12% | 86% | 76% | 55% | 73% |
| 5 | BTV Burlington | 54.5 | 22% | 80% | 48% | 93% | 46% |

Flags: ORH has no fare data (pricing at the median); ACK has under 30 passengers per departure. Weight variants that
change the top-three order: growth -10 and scale +10 (BOS, PWM, BGR); growth +10, utilisation +10, scale -10 and
airfield -10 (BGR, PWM, BOS); pricing +10 (PWM, BGR, BOS); airfield +10 (BOS, BGR, PWM). BGR is a non-hub with 477,626
T12M passengers, BOS a large hub with 20,984,982.

**2. LAX vs SNA congestion.** Index LAX 66.4, SNA 53.6 (0-100).

| | Taxi-out, minutes | Departure delay, minutes | Departures 15+ min late | Departures per runway | Load factor |
|---|---|---|---|---|---|
| LAX | 18.3 (67th) | 15.4 (24th) | 21.0% (55th) | 66,705 (97th) | 81.9% (89th) |
| SNA | 16.1 (37th) | 15.7 (26th) | 21.0% (55th) | 25,724 (84th) | 79.3% (65th) |

LAX leads on taxi-out time and load factor, then departures per runway; delays are similar. LAX is congested on the
airfield, SNA by regulation, which the index does not measure. "LA" resolves to LAX by traffic, and the answer says so. SNA's settlement-agreement limits (12.2 million annual
passengers, 95 average daily departures, a night curfew) come from the sourced constraints table, not the index. Equal
weights: no basis to rank one indicator over another. Live FAA ground stops and delay programs are shown, not scored: a single moment is noisy.

**3. Long-haul share out of Anchorage** (threshold 3,000 statute miles, a parameter).
- Domestic, exact for reporting passenger carriers: 990 of 20,199 On-Time departures = 4.9%.
- All carriers, by route from T-100 segments (2025-09 to 2026-08, 12 of 12 months): 25,608 of 87,705 departures = 29.2%;
  passenger service (classes F, L) 1,081 of 40,214 = 2.7%; cargo service (G, P) 24,527 of 47,491 = 51.6%; domestic
  17.6%; international 98.7%. Route totals match the airport table (87,705; 75,138 domestic; 12,567 international).
- If route data is missing, the labelled fallback applies 4.9% to all domestic departures and adds international by
  average distance: 18.5% here, missing the long domestic freighter routes.
- At 4,000 km (2,485 miles): 17.8% of domestic passenger flights, 9.5% of passenger-service departures and 41.1% of all
  departures; the answer reports both definitions.
- At 31.9 passengers per departure many departures are freighters, and the answer says so; the under-30 flag does not
  fire, so cargo inflates ANC's airfield component unflagged.

**4. Unmet demand at SFO, and why.** The headline is the 85% target; the deficit depends on the target more than on
data. Formula: [design.md §1](design.md#1-scoring-methodology); summing monthly deficits keeps peak-month pressure from
being averaged away; equivalent departures = deficit / current seats per departure (170). In code:
`unmet_demand("SFO", table, 0.80)` for the 80% row.

| Load-factor target | Months above it | Headroom deficit, seats | Equivalent departures |
|---|---|---|---|
| 80% | 9 of 12 | 850,127 | about 4,997 |
| **85%** | 1 of 12 | 67,382 | about 396 |
| 90% | 0 of 12 | 0 | 0 |

At 85% the deficit is 0.2% of SFO's 32.5 million T12M seats, about one departure a day; T12M load factor is 81.7%.
Evidence percentiles (fixed text: "high" at the 75th or above, "low" at the 25th or below): load factor 87th, fare
premium 87th, taxi-out 97th, share delayed 15+ minutes 85th, growth 48th, consistent with an airfield constraint; which
one binds (runways, slots, gates, airline choices) is not measured.

**Coverage.** On-Time covers domestic flights of reporting carriers only; T-100 includes all-cargo carriers. Gate counts
for 10 airports (`data/reference/terminal_gates.csv`) are evidence only; legal limits appear only where the constraints
table lists them (20 sourced rows: JFK, LGA, DCA, EWR, ORD, LAX, SFO, SNA, DAL, LGB, SAN).

## D. Grounding rules (`agent/grounding.py`)
1. **Extraction.** Digits with optional thousands commas and decimals, an optional leading `$` or sign, an optional unit
   (%, percent, pp, k, thousand, M, million, B, billion); ordinal endings (87th) are dropped and the number kept.
2. **Ignored:** dates (YYYY-MM, YYYY-MM-DD), plain years 1900-2100, whole numbers up to 12 without a unit (top 3, 5
   indicators), and numbers glued to letters (T-100, Q3, B737).
3. **Evidence:** every number in the session's tool results (text included) and every number the user wrote, each also
   x100 and /100; at most 20,000 distinct numbers per session.
4. **Matching** uses absolute values at the precision shown: half a unit of the last digit (81.7 matches 81.65 to
   81.75); trailing zeros of a whole number count as rounding (400 matches 396), capped at 2% of the value.
5. **Effect:** the check runs after the answer has streamed; the UI shows the result, which never withholds the answer.
6. **Eval scorer** (`evals/scorer.py`): stricter, with expected values per airport and metric; quoted method constants
   such as the 100,000-passenger cutoff count as unsupported, hence 0.8 "unsupported numbers per answer".

## E. Model choice and evaluation method
The model is set by `OPENAI_MODEL` (`gpt-6.2-sol`, reasoning effort low; comparison in
[§2](#2-llm-provider-and-orchestration)). `temperature` is sent only when set (reasoning models reject it). The
evaluation is deterministic, not LLM-as-judge ([§8](#8-evaluation), [evaluation.md](evaluation.md)); explanations are
reviewed by reading. Both no-tools runs of GPT-6.2 Sol use one neutral prompt (`evals/baseline.py`): 2/24 in the
[golden-set report](../evals/results/latest.md), 3/24 in the 2026-12-07 comparison (effort default vs low; one run
each).

## 1. Language
**Decision.** Python 3.12 with uv, FastAPI, Pydantic, httpx and DuckDB; ruff, mypy `--strict` and pytest in one
`make check`. **Why.** The work is mostly data analysis: Python has the best data libraries, Pydantic gives typed tool
schemas, and reviewers read it widely. **Alternatives considered.**
- TypeScript (Node): weaker data tooling; percentile and window work takes more code.
- Go: little data tooling; more boilerplate for JSON schemas and analysis.
- Rust: slowest to build and change, with no gain at this data size.

## 2. LLM provider and orchestration
**Decision.** OpenAI Responses API with an own agent loop (step limit, streaming events, per-turn trace) behind an
`LLMClient` interface; `gpt-6.2-sol` at low reasoning effort. Azure OpenAI is a configuration change. **Why.** The loop
is short (call the model, run tools, repeat) with no branches or approvals, so it fits one module. All four models pass:
Astra costs four times more for no gain; Terra and Luna leave less margin (Luna is next once a held-out set and repeat
runs show it holds up). **Alternatives considered.**
- OpenAI Agents SDK: extra abstraction; tracing to OpenAI's dashboard; less control of events.
- LangGraph: checkpoints and branching serve long, branching flows this agent does not have.
- LangChain: heavy indirection and frequent API changes for a simple loop.
- Semantic Kernel: suits .NET/Azure shops; its Python SDK is less common and needs more ceremony.
- PydanticAI: another dependency for a loop that fits on a page.
- Anthropic, Amazon Bedrock or local models (build plan): OpenAI had mature strict function calling.
- Other OpenAI models, by BenchLM agentic rank and list price (2026-12-06) and `make eval-models` on 24 cases
  (2026-12-07):

| Model | Agentic rank | USD per 1M in / out | Cases | Median latency | Run cost |
|---|---|---|---|---|---|
| GPT-6.2 Astra | 2nd | 8 / 40 | 24/24 | 9.1 s | $2.74 |
| **GPT-6.2 Sol** | 7th | 2 / 10 | 24/24 | 6.3 s | $0.64 |
| GPT-6.1 Terra | 9th | 1 / 5 | 24/24 | 5.8 s | $0.30 |
| GPT-6 Luna | 44th | 0.10 / 0.50 | 24/24 | 3.4 s | $0.04 |

## 3. Agent pattern
**Decision.** Tool calling over typed tools with strict JSON schemas from Pydantic: `resolve_airports`,
`list_region_airports`, `airport_profile`, `rank_airports`, `compare_congestion`, `long_haul_share`, `unmet_demand`,
`live_airport_status`, and `payback_screen` (added 2026-12-08). The LLM computes no numbers. **Why.** Each tool is
tested and returns numbers with method, period and caveats, so answers trace to tool calls. **Alternatives considered.**
- Structured-output router (one intent plus slots): multi-step questions need extra routing.
- Text-to-SQL over the snapshot: unreviewed logic; wrong joins look right; caveats hard to attach.

## 4. Data store
**Decision.** DuckDB over a dated Parquet snapshot in `data/snapshot/` (six tables, 3.2 MB), with a `manifest.json` of
source URL, API or file, coverage, row count and SHA-256 per table. **Why.** Small, read-only data refreshed in batch:
DuckDB runs windows, joins, the fare regression and percentiles in-process on committed files, so CLI, agent and evals
agree. Revisit with many writers or larger data (Postgres, or S3 Parquet via Athena). **Alternatives considered.**
- pandas or Polars only: window and join logic is harder to review than SQL.
- SQLite: weak analytics functions (no `regr_slope`, limited windows); binary diffs.
- Postgres: a server to run for a read-only 3 MB dataset; offline tests need a container.

## 5. Data sources
**Decision.** Core: BTS T-100 Segment Summary by origin airport (Socrata API `r495-tyji`) and BTS Reporting Carrier
On-Time Performance (TranStats PREZIP monthly files). Context: DOT Consumer Airfare Report Table 1a (Socrata
`tfrh-tu9e`), FAA Passenger Boarding Data CY2025 (XLSX), OurAirports (CSV). FAA NAS Status (XML API) is the only live
call, shown and not scored. **Why.** The smallest free, keyless, scriptable set covering growth, capacity, congestion
and constrained supply. Gaps: a three-month lag, no future schedules, no gate data. **Alternatives considered.**
- FAA NASR (5010 data): a large bundle behind a script page; OurAirports and On-Time cover it.
- OpenSky Network: ADS-B positions add little; history needs an account.
- US Census API: needs a key; a demand driver to add next.
- FAA ATADS: fresher, but web query reports, not an API.
- TSA throughput: fresher, but web pages and PDFs, hard to ingest reliably.
- OAG / Cirium schedules: the best forward capacity data, but a paid licence.

## 6. Frontend
**Decision.** Vite, React, TypeScript, Tailwind v4 and shadcn/ui in `web/`, built to static files that FastAPI serves;
answers stream over SSE from `POST /api/chat`. **Why.** Analysts need tables, charts, a trace panel and streaming; one
origin means no CORS. **Alternatives considered.**
- Next.js: server rendering unused; a second server or a static export to manage.
- SvelteKit: smaller component ecosystem; fewer reviewers know it.
- Plain HTML and JS (the first plan): tables, charts, streaming and the trace panel get messy.
- Streamlit / Chainlit: little control of layout and streaming; harder to host behind our API rules.

## 7. Voice
**Decision.** `/api/voice/transcribe` uses OpenAI STT (`gpt-transcribe`, replacing the gpt-4o transcribe models retired
on 2027-02-26); the text becomes a chat question. `/api/voice/speak` uses ElevenLabs TTS (`eleven_v4_turbo`, priced as
Flash v2.5), else the browser's `speechSynthesis`. **Why.** Transcription must handle codes ("SFO"); voice gets the same
tools, grounding and trace. **Alternatives considered.**
- Browser only (Web Speech API, the first plan): weak outside Chrome; robotic voices.
- OpenAI STT with OpenAI TTS: one vendor, but the voice is weaker than ElevenLabs on long answers.
- OpenAI Realtime API (speech-to-speech): bypasses grounding and trace; higher cost; WebRTC work.

## 8. Evaluation
**Decision.** An own harness: `evals/golden.yaml` holds the four brief questions, follow-ups, out-of-scope and
adversarial prompts; `make eval` runs each through the agent and the same model with no tools, scores both
deterministically and writes `evals/results/latest.md`. **Why.** The truth is a number the analytics compute, so checks
are exact (tools, numbers, refusals). Runs need a key, so they run by hand with dated results, not in CI as the plan
first proposed. **Changed 2026-12-08.** The cross-model harness (`make eval-models`: other OpenAI models, open-weight
models on AWS Bedrock, hosted web search) was removed to keep to the brief; it stays in `4b1f05e`
([evaluation.md](evaluation.md)). **Alternatives considered.**
- BenchLLM: less widely used; adds little over pytest-style checks.
- promptfoo: a Node tool needing custom assertions for Python ground truth (optional runner).
- OpenAI Evals: ties evaluation to one vendor; ground truth must be uploaded.
- DeepEval: most metrics are LLM-judged; a heavier dependency.
- LLM-as-judge: non-deterministic, costs tokens, fooled by confident text.

## 9. Tool exposure
**Decision.** `mcp_server.py` served the agent's own tool registry over MCP (stdio, `make mcp`); the CLI stays a human
interface, not an agent tool. **Changed 2026-12-08:** the MCP server (about 165 lines) was removed, as the brief asks
for chat; it stays in `4b1f05e`, one adapter file to restore. **Why.** One tested tool definition also reaches the
analysts' AI assistants, with typed inputs and a narrow, auditable surface; without MCP-capable assistants, an OpenAPI
description of the same tools. **Alternatives considered.**
- CLI / shell tools for agents: shell access and text to parse; easy to misuse, hard to audit.
- Agent-only tools: the analytics stay locked inside the chat app.
- MCP over Streamable HTTP from the demo (not built): needs OAuth/SSO, per-user limits, audit log.

## 10. Hosting
**Decision.** One non-root container image. The demo runs on a Lightsail Container Service (nano, eu-central-1, about
USD 7 a month); production is designed for ECS Fargate behind an ALB, keys from SSM Parameter Store and logs in
CloudWatch (`deploy/`, not deployed). Both use an access code, rate limits, server-issued thread ids and spend caps
(OpenAI budget, AWS Budgets alert). **Why.** Reviewers may lack an OpenAI key. Lightsail won on cost and setup (about an
hour); its plain environment variables and no WAF are offset by spend-limited keys and private ECR. In a client's cloud
on Azure: Azure Container Apps with Key Vault and Azure OpenAI. More than one task moves rate limits to the ALB/WAF or a
shared store. Runbook and teardown: [deploy/README.md](../deploy/README.md). **Alternatives considered.**
- ECS Fargate for the demo: ALB and NAT gateway about USD 25-30 a month (ECS Express Mode).
- AWS App Runner: closed to new customers since 2026-04-30.
- Lambda with API Gateway: SSE streaming and the DuckDB file need workarounds; cold starts.
- PaaS (Render, Fly.io, Railway): another vendor to approve; keys outside the main cloud account.

## 11. Conversation threads
**Decision.** `ThreadStore` keeps threads and turns in SQLite; `SqliteSessionBackend` saves each thread's model context
behind the `SessionStore` seam, so follow-ups survive a restart (2026-12-07). Server-issued ids are the only key;
localStorage keeps the list; rows are purged after 30 days. **Why.** LangGraph's value is orchestration (pause, branch,
resume); this is storage: one class. **Alternatives considered.**
- LangGraph with a checkpointer (`SqliteSaver`): a graph rewrite and heavy dependency for storage.
- Browser storage only (localStorage): lost when cleared; the client controls the model's history.
- Postgres or DynamoDB: a database to run and pay for, for a single-instance demo.

## 12. Conversation storage: DynamoDB
**Decision.** With `THREADS_TABLE` set, `airport_agent.dynamo` stores threads and sessions in one DynamoDB table with a
30-day TTL; SQLite stays the default locally. An IAM user may only `GetItem`, `PutItem`, `UpdateItem` and `Query` on it;
CloudFormation (`deploy/dynamodb-threads.yaml`) creates both. Deployed on 2026-12-07 with recorded approval. **Why.**
Lightsail has no persistent disk, so each deployment erased the conversations. DynamoDB has no server, costs cents a
month, purges by TTL and has point-in-time recovery; tested on moto. Rollback: redeploy without `THREADS_TABLE`, delete
the key and stack. **Alternatives considered.**
- Postgres (RDS or a Lightsail database): about USD 15 a month and a server for one small table.
- SQLite replicated to S3 (Litestream): still one writer, a sidecar, a restore on every start.
- Keep SQLite until the next deployment: the demo loses every conversation on each update.

## Considered in the build plan and not used
The build plan (2026-12-06) ran in phases, each ending with a green `make check` (CI on GitHub Actions, Conventional
Commits; hand-computed fixtures and a scripted fake LLM). It also considered:
- Revenue-uplift indicator from an assumed revenue per enplanement: became `payback_screen`.
- An Anthropic adapter first (OpenAI chosen, §2); temperature 0 (sent only when set); Secrets Manager (SSM SecureString
  instead).
- Min-max normalisation and hub-class peer groups ([B](#b-kpi-formulas)), RAG, an AI gateway, a queue, an orchestrator
  and OpenTelemetry traces ([engineering choices](#engineering-choices-behind-this-build)).
- Not built: FAA capacity benchmarks (the rest is in [J](#j-what-id-do-next)).

## Engineering choices behind this build
Six choices made for this build, each under the question it answers.

### MCP or a CLI as the agents' interface?
One typed tool registry: the agent calls it in process, the CLI serves people. For other agents, MCP over the same
registry rather than a shell; a stdio MCP server was built, then left out of this version ([§9](#9-tool-exposure)).

### LangChain or LangGraph?
Neither: a 265-line loop is enough for one model, nine tools and short turns. LangGraph once a flow must branch, wait
for a human or resume after a crash ([§2](#2-llm-provider-and-orchestration)).

### RAG?
Not for numbers, which come from SQL. If added (not built): one more tool over master plans, FAA capital-programme
documents and news; answers cite passages; grounding tells tool numbers from quoted ones; retrieval gets its own
evaluation (recall, citation faithfulness). Retrieved text is untrusted input.

### Many services and agents on shared models?
Not built. First, rate limit, busy lock and session cache move to shared state (a DynamoDB conditional write, or Redis).
With many teams and agents (say 200 services), tokens per minute and spend are scarce: an AI gateway (per-team quotas,
priority classes, a 429 with retry-after, model routing and fallback, one cost report); SQS-style queues for batch
scoring, Kafka only for replayed event streams; the typed tools over MCP with the user's identity; an orchestrator only
for long, branching flows; deploys gated on evals; OpenTelemetry traces.

### Which AI engineering practices?
Strict tool schemas, a grounding check ([D](#d-grounding-rules-agentgroundingpy)), deterministic evals against a
no-tools baseline ([§8](#8-evaluation)), per-turn traces, a cacheable prompt and context trimming.

### Dockerfile or ECS task definition?
The multi-stage, non-root `Dockerfile` builds the image (frontend and snapshot baked in, secrets at run time); the ECS
task definition in `deploy/`, not deployed, says how it runs (0.5 vCPU, 1 GB, port 8000, `/api/health`, SSM Parameter
Store, a task role limited to the conversations table). The demo runs the same image on Lightsail ([§10](#10-hosting)).

## I. Taking it to a client
Fit the analysts' shortlist workflow (checkable, exportable sources); agree data contracts per source (schema, refresh
schedule, owner, alerts); back-test the weights against past investments; track time to a first shortlist, answers with
no unsupported numbers, analyst corrections and shortlisted airports reaching deeper review.

## J. What I'd do next
1. Route-level T-100 data, to see which markets drive growth and where capacity is missing.
2. Gate and terminal inventory (airport master plans, FAA data) for real capacity, not proxies.
3. OAG or Cirium schedules for forward-looking capacity.
4. Census demand drivers: population and income growth in each airport's catchment.
5. Terminal-level revenue (concessions, parking, rents) and project cost data for the payback.
6. Evals in CI against a recorded model, so regressions show up on every change.
7. Authentication and per-user history for the chat app.
