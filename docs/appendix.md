# Appendix to design.md

Date: 2026-12-08. Detail for [design.md](design.md): design details A to E (data flow, formulas,
worked answers, grounding rules, model choice); decisions 1 to 12, taken 2026-12-06 to 2026-12-08
(the choice, every alternative with the reason it lost, and what would change it; condensed from
the former records `docs/decisions/0001` to `0012`, same numbers, and the build plan
`docs/plan.md`); six [design questions](#design-questions) beyond the brief; and
[what I'd do next](#j-what-id-do-next). Numbers are from the snapshot built 2026-12-07 (T-100
2025-09 to 2026-08, On-Time 2025-10 to 2026-09, DOT airfare 2025-Q2 to 2026-Q1);
`uv run airport-agent brief` reproduces them.

## A. Data flow and runtime

```mermaid
flowchart LR
    Ingestion["Ingestion (batch, make refresh)<br/>BTS T-100 API, BTS On-Time files,<br/>DOT airfare API, FAA boardings XLSX,<br/>OurAirports CSV"] --> SNAP[("data/snapshot<br/>Parquet + manifest.json")]
    SNAP --> AN["Analytics (DuckDB SQL + Python)<br/>KPIs, score, congestion,<br/>long-haul, unmet demand"]
    AN --> CLI[CLI: airport-agent]
    AN --> TOOLS["Tool registry<br/>9 typed tools"]
    FAA[FAA NAS Status API<br/>live, shown not scored] --> TOOLS
    TOOLS --> LOOP["Agent loop<br/>OpenAI tool calling<br/>+ grounding check + trace"]
    LOOP --> API["FastAPI<br/>SSE /api/chat, voice"]
    API --> UI["Web chat<br/>Vite + React"]
```

- **Ingestion** (`make refresh`, about 400 MB): BTS T-100 and DOT fares via Socrata APIs; On-Time
  (aggregated to route-month rows), FAA boardings and OurAirports as files; six Parquet files
  (3,222,445 bytes; 3,225,659 with the manifest). `manifest.json` records source URL, API or file,
  coverage, row count and SHA-256 per table ([data.md](data.md#sources-and-freshness); [§4](#4-data-store)).
- **Tools** (the nine in [§3](#3-agent-pattern)): Pydantic inputs as
  strict JSON schemas; floats rounded to four decimals; long lists as a count plus a sample; errors
  returned to the model as data. FAA hub class is shown, not used in percentiles.
- **Agent loop** (`agent/core.py`, 265 lines): parallel tool calls run before the next step. Events:
  tool call, tool result, reasoning summary, text delta, final (grounding result and trace: model,
  steps, tokens, estimated cost, latency, tool calls), error. Logs carry counts, not user text.
- **Bounds:** 8 model steps a turn (the last with `tool_choice="none"`); 4,000 characters a message
  (2,000 via the web API); `store=False`, so the provider keeps no conversation state beyond its
  standard abuse-monitoring retention. Past 120,000 characters the oldest tool outputs become a
  marker, then the oldest turns go (at most 20). Threads: SQLite, or DynamoDB with `THREADS_TABLE`,
  purged 30 days after last activity (SQLite at startup and every 100 new threads; DynamoDB by TTL).
- **API and UI:** FastAPI streams SSE to a React chat (answer, tables and charts from tool output,
  trace, grounding result). Optional access code on `/api` routes except health, plus a reviewer
  code; 20 requests a minute per client; voice 6 a minute and a daily budget (20,000 spoken
  characters, 200 transcriptions). Limits, busy lock and session cache are in memory, per process.

## A2. Deployed demo: services and data stores

Hosted demo only, beyond the brief; nothing here is needed to grade it.

- **One container, no database server.** Browser -> Lightsail container service (HTTPS,
  `X-Access-Code`) -> one image from ECR: FastAPI and uvicorn, the agent loop, the Parquet snapshot
  read with DuckDB. One DynamoDB table holds threads (title, turns, access label) and session
  context ([§11](#11-conversation-threads), [§12](#12-conversation-storage-dynamodb)). Each code
  sees only its threads.
- **Secrets.** OpenAI, ElevenLabs and AWS keys and access codes are container environment variables;
  the AWS key's IAM user is limited to that table (`deploy/iam-task-role-policy.json`; SSM Parameter
  Store in the ECS design). External calls: OpenAI (Responses API, `store=false`; speech to text),
  FAA NAS Status for the live tool, ElevenLabs for read-aloud; BTS and DOT only in `make refresh`.

## B. KPI formulas

| KPI | Formula | Source |
|---|---|---|
| Scale | T12M passengers (passengers departing the airport, all carriers, cargo carriers included) | T-100 |
| Growth | T12M passengers / prior T12M passengers - 1, only if all 12 prior months exist | T-100 |
| Utilisation | T12M passengers / T12M seats | T-100 |
| Airfield intensity | T12M departures / open hard-surface runways; all open runways if none is hard. Hard means a surface code in a fixed list (ASP, CON, PEM, BIT, ASPH, CONC, ASPHALT, CONCRETE), matched exactly | T-100, OurAirports |
| Pricing power | Passenger-weighted mean, over every DOT market the airport is an end of, of (market fare / expected fare) - 1. Expected fare comes from one national fit, ln(fare) = a + b ln(distance), over all markets | DOT airfare |

A KPI's percentile uses the universe airports that have it, so the 84 without fare data get the
neutral 0.5 for pricing. The congestion index averages only the indicators an airport has: HVN, ILG
and LAL have no On-Time data, so their index rests on the two T-100 indicators.

**Why national percentiles.** Min-max within the airports compared (the first draft) makes every
KPI 0 or 1 for two airports; a national percentile reads as "higher than X% of comparable US
airports" in every question.

## B2. Score details: missing data, robustness, feasibility

**Missing data and flags.** The rules (median fill, bounds, the 80% coverage cut) are in
[design.md §1](design.md#1-scoring-methodology). Airports under 100,000 passengers are excluded
with the reason. DOT fare data covers 144 of the 228 universe airports, so pricing is neutral for
the other 84 (ORH in New England; ANC). Under 30 passengers per departure is flagged, as
freighters or small aircraft inflate departure measures (ACK, 13.0); ANC, at 31.9, is just above
the line.

**Robustness and near ties.** Each weight moves by ±10 points (renormalised): ten variants. New
England: BGR 65.7, BOS 64.0 and PWM 63.6 are a near tie; the order changes in 8 of 10 variants
(first place BGR 6, BOS 3, PWM 1; listed in [C](#c-the-briefs-four-questions-worked)); the set
never changes. The prompt says never to call the order stable (no eval case checks it yet).

**Feasibility screen, beside the score.** Where runways or slots bind, a terminal alone may not
help, so each ranked airport gets a status from the same percentiles: *potential_airfield_constraint*
(high demand, at least two of taxi-out, delays and departures per runway at or above the 75th
percentile), *investigate_terminal_expansion* (high demand without that), *weak_demand_signal*
(load factor below the 75th percentile and not both growth and fare premium high) or
*insufficient_evidence* (fewer than two airfield signals, or no load factor). Thresholds are
uncalibrated and stated; missing data never reads as favourable; the score stays unchanged.

**What the numbers can and cannot say.** T-100 counts departing passengers, about half an
airport's published total: comparisons hold, totals look low. Load factor shows full flown seats,
not full gates, and can mean airlines holding capacity back; a fare premium can reflect weak
competition; runway count is not capacity. Rejected demand is not observable: the headroom deficit
is a proxy, not an estimate or a lower bound. SFO's deficit is 0.2% of its seats, from one month
above 85%; at an 80% target it is 850,127 seats. The "why" readings are fixed text by percentile,
so "the airfield is the constraint" is a hypothesis, not a measured cause.

## C. The brief's four questions, worked

**1. New England, terminal expansion.** The answer is the terminal-fit shortlist: PWM, BDL and BTV
(terminal due diligence), BOS (potential airfield constraint), HVN (insufficient evidence), then BGR
and the rest (weak demand signal). Ten airports qualify; 47 smaller ones are excluded with a reason.
Score input below; component columns are percentiles.

| # | Airport | Score | Growth | Utilisation | Scale | Pricing | Airfield |
|---|---|---|---|---|---|---|---|
| 1 | BGR Bangor | 65.7 | 95% | 72% | 37% | 43% | 55% |
| 2 | BOS Boston | 64.0 | 28% | 81% | 93% | 51% | 90% |
| 3 | PWM Portland | 63.6 | 43% | 88% | 59% | 76% | 58% |
| 4 | BDL Hartford | 56.1 | 12% | 86% | 76% | 55% | 73% |
| 5 | BTV Burlington | 54.5 | 22% | 80% | 48% | 93% | 46% |

Flags: ORH has no fare data (pricing at the median); ACK has under 30 passengers per departure.
Weight variants that change the top-three order (8 of 10; none changes membership): growth -10
(BOS, PWM, BGR), growth +10 (BGR, PWM, BOS), utilisation +10 (BGR, PWM, BOS), scale -10 (BGR, PWM,
BOS), scale +10 (BOS, PWM, BGR), pricing +10 (PWM, BGR, BOS), airfield -10 (BGR, PWM, BOS),
airfield +10 (BOS, BGR, PWM). BGR leads on growth (95th percentile), BOS on scale (93rd); BGR is a
non-hub with 477,626 T12M passengers, BOS a large hub with 20,984,982. Screen: PWM (load factor
88th, airfield normal) is a due-diligence candidate; BOS has elevated taxi-out, delays and
departures per runway; BGR's load factor (72nd) is below the demand threshold.

**2. LAX vs SNA congestion.** Index LAX 66.4, SNA 53.6 (0-100).

| Indicator | LAX | SNA |
|---|---|---|
| Taxi-out, minutes | 18.3 (67th) | 16.1 (37th) |
| Departure delay, minutes | 15.4 (24th) | 15.7 (26th) |
| Departures 15+ min late | 21.0% (55th) | 21.0% (55th) |
| Departures per runway | 66,705 (97th) | 25,724 (84th) |
| Load factor | 81.9% (89th) | 79.3% (65th) |

LAX leads mainly on taxi-out time and load factor, then departures per runway; delays are similar.
"LA" resolves to LAX by traffic, and the answer says so. SNA's settlement-agreement limits (12.2
million annual passengers, 95 average daily departures, a night curfew) come from the sourced
constraints table, beside the index: LAX is congested on the airfield, SNA by regulation, which
the index does not measure. Equal weights: no defensible basis to rank one indicator over another.
Live FAA ground stops and delay programs are shown, not scored: a single moment is noisy.

**3. Long-haul share out of Anchorage** (threshold 3,000 statute miles, a parameter).
- Domestic, exact for reporting passenger carriers: 990 of 20,199 On-Time departures = 4.9%.
- All carriers, route by route from T-100 segments (2025-09 to 2026-08, 12 of 12 months): 25,608
  of 87,705 departures = 29.2%; passenger service (classes F, L) 1,081 of 40,214 = 2.7%; cargo
  service (G, P) 24,527 of 47,491 = 51.6%; domestic 17.6%; international 98.7%. Route totals match
  the airport-level T-100 table (87,705; 75,138 domestic; 12,567 international).
- If route data is missing, the labelled fallback applies 4.9% to all domestic departures and
  adds international by average distance: 18.5% here, missing the long domestic freighter routes.
- At 4,000 km (2,485 miles): 17.8% of domestic passenger flights, 9.5% of passenger-service
  departures and 41.1% of all departures; the answer reports both definitions.
- At 31.9 passengers per departure many departures are freighters, and the answer says so; the
  under-30 flag does not fire, so ANC's airfield component is inflated by cargo unflagged.

**4. Unmet demand at SFO, and why.** The answer leads with the why and gives the deficit over
targets (80%, 85%, 90%: 850,127, 67,382 and 0 seats): it depends on the target more than on data.

```
headroom deficit      = sum over the 12 months of max(0, passengers_m / 0.85 - seats_m)
equivalent departures = deficit / current seats per departure
```

Summing monthly deficits keeps peak-month pressure from being averaged away. SFO: T12M load
factor 81.7%, one month above 85%, a deficit of 67,382 seats, about 396 equivalent departures at
170 seats (about one a day, 0.2% of its 32.5 million T12M seats). At 80% (the target lines of
`uv run airport-agent brief`; `unmet_demand("SFO", table, 0.80)` in code) nine months are above
it: 850,127 seats, about 4,997 departures. Evidence percentiles (fixed text: "high" at the 75th
or above, "low" at the 25th or below): load factor 87th, fare premium 87th, taxi-out 97th, share delayed 15+ minutes 85th, growth
48th, consistent with an airfield constraint; which one binds (runways, slots, gates, airline
choices) is not measured.

**Coverage.** On-Time covers domestic flights of reporting carriers only; T-100 includes all-cargo
carriers. Gate capacity and use, noise rules and funded projects are not in the data (gate counts
for 10 airports in `data/reference/terminal_gates.csv` are evidence only); legal limits only where the constraints table lists them (20
sourced rows: JFK, LGA, DCA, EWR, ORD, LAX, SFO, SNA, DAL, LGB, SAN).

## D. Grounding rules (`agent/grounding.py`)

1. **Extraction.** Digits with optional thousands commas and decimals, an optional leading `$` or
   sign, an optional unit (%, percent, pp, k, thousand, M, million, B, billion); ordinal endings
   (87th) are dropped and the number kept.
2. **Ignored:** dates (YYYY-MM, YYYY-MM-DD), plain years 1900-2100, whole numbers up to 12 without
   a unit (top 3, 5 indicators), and numbers glued to letters (T-100, Q3, B737).
3. **Evidence:** every number in the session's tool results (text included) and every number the
   user wrote, each also x100 and /100; at most 20,000 distinct numbers per session.
4. **Matching** uses absolute values at the precision shown: half a unit of the last digit (81.7
   matches 81.65 to 81.75); trailing zeros of a whole number count as rounding (400 matches 396),
   capped at 2% of the value.
5. **Effect:** the check runs after the answer has streamed; the result (ok, unsupported numbers,
   numbers checked) is shown in the UI and never withholds the answer.

Known limit: membership, not binding. Swapping LAX's and SNA's values would pass, and a number the
user typed is accepted; a next version would bind (airport, metric, value). The eval scorer
(`evals/scorer.py`) is stricter (expected values per airport and metric; quoted method constants
such as the 100,000-passenger cutoff count as unsupported, hence 0.8 "unsupported numbers per answer").

## E. Model choice and evaluation method

The model is set by `OPENAI_MODEL`; the docs use `gpt-6.2-sol` at reasoning effort low. All four
OpenAI models in the 2026-12-07 comparison passed 24/24 as the agent, so the choice rests on cost,
latency and headroom; Luna is next after a held-out set and repeat runs ([§2](#2-llm-provider-and-orchestration),
[evaluation.md](evaluation.md)). `temperature` is sent only when set (reasoning models reject it).
The loop speaks the OpenAI Responses API through an `LLMClient` interface; a second provider would
be a second adapter, not built.

The evaluation is deterministic, not LLM-as-judge ([§8](#8-evaluation)); explanation quality is
reviewed by reading answers. Both no-tools runs of GPT-6.2 Sol use one neutral prompt
(`evals/baseline.py`): 2/24 in the [golden-set report](../evals/results/latest.md), 3/24 in the
2026-12-07 comparison (effort default vs low; one run each, within run-to-run variation).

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
model with no tools, scores both deterministically and writes `evals/results/latest.md`.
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

**Why.** Reviewers may lack an OpenAI key. Lightsail won on cost and setup (about an hour); its plain environment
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
- Revenue-uplift indicator from an assumed revenue per enplanement: became `payback_screen`.
- An Anthropic adapter first (OpenAI chosen, section 2); temperature 0 (sent only when set);
  Secrets Manager (SSM Parameter Store, SecureString, instead).
- Min-max normalisation and hub-class peer groups ([B](#b-kpi-formulas)), RAG, an AI gateway,
  a queue, an orchestrator and OpenTelemetry traces ([design questions](#design-questions)).
- Not built: route-level data, a gate inventory, FAA capacity benchmarks, user auth.

## Design questions

Six questions beyond the brief; nothing here is needed to grade it.

### MCP or a CLI as the agents' interface?

One typed tool registry: the agent calls it in process, the CLI serves people. For other agents,
MCP over the same registry rather than a shell; a stdio MCP server was built and left out of this
version, since the brief asks for chat. Alternatives: [§9](#9-tool-exposure).

### LangChain or LangGraph?

Neither: a 265-line loop is enough for one model, nine tools and short turns. LangGraph once a
flow must branch, wait for a human or resume after a crash. Alternatives:
[§2](#2-llm-provider-and-orchestration).

### RAG?

Not for numbers, which come from SQL. If added (not built): one more tool over master plans, FAA
capital-programme documents and news (airport, year and type as metadata); answers cite passages;
grounding tells tool numbers from quoted ones; retrieval gets its own evaluation (recall, citation
faithfulness). Retrieved text is untrusted input.

### Many services and agents on shared models?

Not built. Rate limit, busy lock and session cache move from one process to shared state first (DynamoDB
holds threads; lock and limits via a conditional write or Redis). For many teams and agents (say
200 services) on shared models, tokens per minute and spend are scarce: an AI gateway (per-team
quotas, priority classes, a 429 with retry-after, model routing and fallback, one cost report);
SQS-style queues for batch scoring, Kafka only for replayed event streams; the typed tools over MCP
with the user's identity; an orchestrator only for long, branching flows (a due-diligence report
awaiting review); deploys gated on evals; OpenTelemetry traces with service-level objectives.

### Which AI engineering practices?

Strict tool schemas, a grounding check, deterministic evals against a no-tools baseline, per-turn
traces, a cacheable prompt, context trimming: [design §3](design.md#3-where-ai-is-used-and-where-it-is-not),
[D](#d-grounding-rules-agentgroundingpy), [§8](#8-evaluation).

### Dockerfile or ECS task definition?

The multi-stage, non-root `Dockerfile` builds the image (frontend and snapshot baked in, secrets at
run time); the ECS task definition in `deploy/`, not deployed, says how it runs (0.5 vCPU, 1 GB, port
8000, `/api/health`, SSM Parameter Store, a task role limited to the conversations table). The demo
runs the same image on Lightsail ([§10](#10-hosting), [deploy/README.md](../deploy/README.md)).

## I. Taking it to a client

Fit the analysts' shortlist workflow (checkable, exportable sources); agree data contracts per source
(schema, refresh schedule, owner, alerts; licensed schedules and deal data); back-test the weights
against past investments; track time to a first shortlist, answers with no unsupported numbers,
analyst corrections and shortlisted airports reaching deeper review.

## J. What I'd do next

1. Route-level T-100 data, to see which markets drive growth and where capacity is missing.
2. Gate and terminal inventory (airport master plans, FAA data) for real capacity, not proxies.
3. OAG or Cirium schedules for forward-looking capacity.
4. Census demand drivers: population and income growth in each airport's catchment.
5. Terminal-level revenue (concessions, parking, rents) and project cost data for the payback.
6. Evals in CI against a recorded model, so regressions show up on every change.
7. Authentication and per-user history for the chat app.
