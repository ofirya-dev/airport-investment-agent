# Plan: Airport Investment Intelligence Agent

Date: 2026-12-06. Status: approved; this document is the plan the build follows.

## 0. Decisions so far (2026-12-06)
| Area | Decision | Alternatives recorded in `docs/decisions/` |
|---|---|---|
| Backend language | Python 3.12, FastAPI, Pydantic v2 | TypeScript, Go, Rust |
| LLM | OpenAI (Responses API, function calling, strict structured outputs), behind an `LLMClient` interface; Azure OpenAI by config | Anthropic, Bedrock, local models |
| Agent pattern | Tool calling with a small, typed tool set and an own loop (no framework) | OpenAI Agents SDK, LangGraph, LangChain, Semantic Kernel, PydanticAI; structured-output router; text-to-SQL |
| Evaluation | Own golden-set harness with deterministic checks, plus a no-tools baseline; promptfoo config as an optional runner | BenchLLM, promptfoo, OpenAI Evals, DeepEval, LLM-as-judge |
| Data store | DuckDB over a dated Parquet snapshot | pandas/Polars only, SQLite, Postgres |
| Frontend | Vite + React + TypeScript + Tailwind + shadcn/ui; charts from tool output; SSE streaming | Next.js, SvelteKit, plain JS, Streamlit/Chainlit |
| Voice | Speech-to-text: OpenAI. Text-to-speech: ElevenLabs, falling back to the browser voice when no key | Browser only, OpenAI TTS, OpenAI Realtime |
| Tool access | Same tool registry served to the agent and as an MCP server | Agent-only tools, CLI/shell tools |
| Hosting | Hosted demo on infrastructure we run; keys stay server-side and are never shared. Platform pending approval |
| Data | BTS T-100 and BTS On-Time as the core; DOT airfare, FAA NAS status, FAA boardings and OurAirports for context | FAA NASR, OpenSky, Census, FAA ATADS, TSA throughput, OAG/Cirium (paid) |

Every decision gets a short ADR: options, estimated build time, pros and cons, the choice, and what would change it.

## 1. The brief, in short

Source: the take-home brief (July 2026), paraphrased here; the original document is not redistributed.
Timeframe: 24 hours, "achievable in about one day".
Prioritise clarity, reasoning and design over completeness or polish.

Goal: help analysts at a US airport-modernisation investor find airports where renovation will be most profitable,
based on growth in flight and passenger capacity.

Example questions the agent must answer:
1. Which airports in New England are strong candidates for terminal expansion?
2. Compare LA and Santa Ana airport congestion levels.
3. What is the percentage of long-haul flights out of Anchorage airport?
4. What is the unmet flight demand at SFO and why?

| # | Requirement | How the plan meets it |
|---|---|---|
| R1 | Use public APIs for airport/aviation data | BTS + DOT open-data (Socrata) APIs, FAA NAS Status API, OurAirports open data. All verified reachable on 2026-12-06, no key needed |
| R2 | Rank or compare airports by a defined KPI | Deterministic KPI + scoring module (§4) |
| R3 | Explain its reasoning clearly | Every tool returns the numbers, formula, weights, data period and caveats; the answer cites them |
| R4 | Conversational follow-ups | Server-side conversation history; tool results stay in context ("and what about Portland?") |
| R5 | Deterministic scoring, not only LLM output | All numbers come from Python; the LLM only picks tools and writes prose |
| R6 | Chat interface (voice is a bonus) | Small web chat page; voice in/out via the browser Web Speech API |
| R7 | Communicate assumptions, uncertainty, scope | Each tool result carries `assumptions`, `caveats` and a `confidence` level; the UI shows them |
| D1 | Source code | This repo |
| D2 | Short design doc: scoring, trade-offs, where AI is used | `docs/design.md` (2-3 pages) |

## 2. Data sources (checked live on 2026-12-06)

Two BTS datasets carry the analysis; the others add context, peer groups and name resolution.

| Source | Access | What it gives | Freshness | Role |
|---|---|---|---|---|
| BTS T-100 Segment Summary by Origin Airport (`data.bts.gov` `r495-tyji`) | REST (Socrata), no key | Per airport and month: departures, passengers, seats, load factor, average distance, domestic/international split | Monthly, to 2026-08 | Core: demand and capacity |
| BTS Reporting Carrier On-Time Performance (TranStats PREZIP) | Monthly ZIP, no key | Every domestic flight of reporting carriers: delays, taxi-out time, distance | Monthly, to 2026-09 | Core: congestion and stage length |
| DOT Consumer Airfare Report Table 1a (`data.transportation.gov` `tfrh-tu9e`) | REST (Socrata), no key | Per airport pair and quarter: passengers/day, average fare, distance | Quarterly, to 2026 Q1 | Pricing power (constrained supply) |
| FAA NAS Status API | REST (XML), no key | Ground stops, ground delay programs, closures | Live | Current state, shown not scored |
| FAA Passenger Boarding Data CY2025 | XLSX, no key | Official enplanements and hub class (large/medium/small) | Annual | Peer groups |
| OurAirports | CSV, public domain | Codes, names, state, coordinates, open runways | Continuous | Name and region resolution; runway count |

Considered and not used (reasons in `docs/decisions/`): FAA NASR 5010 data (runways and
operations, but published as a large bundle behind a script-rendered page; OurAirports covers runways and
On-Time covers operations), OpenSky Network (historical data needs an account; live
positions add little to these questions), Census API (needs a key; a demand driver worth adding next), FAA ATADS and
TSA throughput (fresher, but web reports and PDFs), commercial schedules such as OAG or Cirium (the best forward-looking
capacity data, not free).

Known gaps, stated in the README and in the agent's answers:
- On-Time covers domestic flights of reporting carriers only. International stage length comes from T-100 averages.
- No public gate or terminal capacity data. Terminal pressure is inferred from passengers and load factor.
- T-100 includes all-cargo carriers. Anchorage is a major cargo hub, so answers separate passenger and all flights.
- REST APIs and published files are both used; each source is labelled as one or the other.

Data is pulled by a batch ingestion job into a dated snapshot (see §3). A small snapshot is committed so the app,
tests and evals run without network access; `make refresh` rebuilds it from the live APIs.

## 3. Architecture

```
Ingestion job (batch, `make refresh`)                Serving (FastAPI)
  BTS / DOT Socrata APIs, OurAirports  --->  data/snapshot/*.parquet  <---  Analytics (pure Python, deterministic)
  writes a dated, versioned snapshot          (+ manifest: sources,          KPIs, normalisation, scores, estimates
                                               periods, row counts)                 |
                                                                          Tool registry (typed, JSON-schema)
                                                                          resolve_airports, airport_profile,
                                                                          rank_airports, compare_airports,
                                                                          unmet_demand, long_haul_share, live_status
                                                                             |                     |
                                                   Agent loop (own orchestration,        MCP server (same tools,
                                                   provider tool-calling API)            stdio) for any MCP client
                                                             |
                                                   Browser chat (HTML/JS, Web Speech API for voice), trace panel
FAA NAS Status API is the only live call at chat time (current delays), with a timeout and a "not available" fallback.
```

Why split ingestion from serving: chat answers are fast and reproducible (same snapshot, same numbers), the public
APIs are not hit on every question, and the snapshot is what tests and evals run against. In production the same split
becomes a scheduled job writing to a warehouse table.

Language: **Python 3.12** (FastAPI, httpx, pydantic, pytest, ruff, mypy). The brief does not name a language; Python
fits the data work and is the lingua franca for reviewers.

Choices that need a stated reason (each gets a short paragraph in `docs/design.md`):
- **Own agent loop, not LangChain/LangGraph.** The loop here is short: call model, run tools, repeat, with a step
  limit. A graph framework earns its place with long-running, branching flows that need checkpoints and human approval
  mid-flow; this agent has none, so a framework would add a dependency and indirection a reviewer must read through.
- **No RAG.** The questions are about structured statistics, so tool calls over a table answer them exactly. RAG fits
  the next step: unstructured sources such as airport master plans, FAA capital programme documents and news, retrieved
  with citations to add qualitative context ("is an expansion already funded?").
- **Tools exposed twice: in-app agent and MCP.** One tool registry, two transports. The MCP server lets an analyst use
  the same deterministic tools from any MCP-capable assistant, which is how this would plug into a client's existing
  AI tooling. Chosen over letting an agent run shell/CLI commands because it gives typed inputs, structured outputs and
  a narrow, auditable surface.

Where AI is used, and where it is not:
- LLM: understanding the question, resolving loose names ("LA" -> LAX, "New England" -> CT/MA/ME/NH/RI/VT), choosing
  tools and arguments, follow-up context, and writing the explanation.
- Not LLM: every number, ranking, score and estimate. The LLM is instructed (and tested) to quote tool output only.

## 4. Scoring methodology (deterministic)

All KPIs use the trailing 12 months (T12M) ending at the latest month in T-100, so seasonality cancels out.

### 4.1 KPIs per airport
| KPI | Formula | Why it matters for an investor |
|---|---|---|
| Scale | T12M passengers | Revenue base for a terminal project |
| Growth | T12M passengers / prior T12M − 1 (and vs 2019 as context) | Rising demand pays back new capacity |
| Utilisation | T12M load factor (passengers / seats) | Full planes = demand pressing on supply |
| Airfield intensity | T12M departures / runway count | Proxy for airfield congestion |
| Pricing power | Average fare per mile vs national fare-per-mile curve for the same distance band (DOT table) | High fares for the distance signal constrained supply |

### 4.2 Expansion-opportunity score (0-100)
Place each KPI as a percentile among US airports with at least 100,000 passengers in the trailing twelve months,
then take a weighted sum. (First drafted as min-max within the comparison set; changed during the build because
min-max over two airports always yields 0 and 1, and scores were not comparable between questions.) Default weights: growth 30, utilisation 25, scale 20, pricing power 15, airfield intensity 10. Weights
are echoed in every result and can be overridden per question. A sensitivity check reports whether the top-3 changes when
any single weight moves ±10 points, so the answer can say how robust the ranking is.

### 4.3 Congestion index (question 2)
Average taxi-out time, average departure delay and on-time share (On-Time), departures per runway (On-Time and T-100 over OurAirports runways),
load factor (T-100), plus live FAA delay programs (shown, not scored, because a
single snapshot is noisy). Known structural constraints (e.g. SNA's operating curfew and passenger cap) are mentioned
only as "context to verify", never as computed facts.

### 4.4 Long-haul share (question 3)
Definition (assumption, editable): long-haul = stage length ≥ 3,000 statute miles. The tool reports:
- the exact share of domestic departures at or above the threshold (On-Time, distance per flight),
- international departures and their average distance (T-100),
- a combined figure with its coverage stated, and passenger vs all-flights views (most ANC long-haul flights are
  freighters, which On-Time does not cover).

### 4.5 Unmet demand (question 4)
Deterministic lower-bound estimate: for each of the last twelve months, seats needed to carry that month's
passengers at a target load factor (default 85%, a common practical ceiling; US airports average about 80-83%),
minus seats flown; positive shortfalls are summed, so peak months are not averaged away, and converted to extra
departures at the airport's average seats per departure. "Why" comes from evidence placed as percentiles: load
factor, fare premium, taxi-out time, delay share and growth. The answer states that true spilled demand is
unobservable and this is an indicator, not a forecast.

### 4.6 From capacity to profit (the investor's actual question)
The goal says "most profitable", but the KPIs above measure demand pressure, not money. A simple deterministic
**revenue-uplift indicator** closes that gap: incremental annual passengers if the airport reached the target load
factor on added capacity, times an assumed airport revenue per enplanement (aeronautical + non-aeronautical). The
per-passenger revenue is an editable assumption with its source cited; if no defensible public figure is found, the
value is shown as a clearly labelled placeholder. It is reported next to the score, not blended into it, so the ranking
stays explainable.

## 4b. Production qualities
- **Traceability:** every answer has an expandable "how I got this" panel: tool calls, arguments, data period, sources.
  The same trace is logged as structured JSON (counts and timings, no user text in logs by default).
- **Grounding check:** after the answer is written, a deterministic check flags any number in the answer that does not
  appear in the tool outputs of that turn. The UI shows a warning when that happens.
- **Reliability:** HTTP timeouts and retries with backoff on data APIs, stale-cache fallback, a max-steps limit on
  the agent loop, a token budget per turn, and graceful messages when a source is down.
- **Scope guard:** the system prompt keeps the agent on US airport investment analysis. It declines investment advice
  framed as a recommendation to buy, and labels output as analysis support.
- **Cost and latency:** tokens, cost estimate and latency per turn appear in the trace.
- **Provider interface:** one small `LLMClient` protocol; Anthropic adapter first, others pluggable.
- **Determinism and caching:** temperature 0, prompt caching for the stable system prompt and tool schemas.
- **Evals:** a golden set of questions (the four from the brief plus follow-ups and out-of-scope ones) with expected
  tool calls and key numbers; checks are deterministic, not LLM-as-judge, so they can run in CI against a recorded model.
- **One-command run:** `make run` locally and a `Dockerfile` (multi-stage, non-root); CI on GitHub Actions (lint,
  types, tests).
- **Deployment sketch, not deployed:** `deploy/` holds an example ECS task definition (CPU/memory, port, health check,
  API key from SSM/Secrets Manager, log driver) to show how the image would run on AWS. The README says plainly that
  it was not deployed.
- **Guard against overbuilding:** the brief rewards clarity over completeness. Everything above stays small; anything
  bigger goes to "What I would do next".

## 5. Trade-offs (to expand in docs/design.md)
- Public summary data over rich commercial data (OAG, Cirium): free and reproducible, but coarse.
- Relative scores within a set over absolute thresholds: easy to explain, but a score of 90 means "best of this set".
- Own orchestration over a framework: less code to read, full control of the loop and logging.
- Cache + recorded fixtures: deterministic demos and tests, at the cost of data being up to a day old.

## 6. Tests and checks
- Unit tests for every KPI and the score (hand-computed fixtures, edge cases: missing months, zero runways, new airports).
- Data client tests against recorded API responses (no network in CI).
- Agent loop tests with a scripted fake LLM: tool dispatch, error handling, follow-up context, max-iterations guard.
- A small eval: the four brief questions run against the real model, checked for the right tools and that every number
  in the answer appears in tool output. Run manually (needs a key), results written to `docs/eval-results.md`.
- `ruff`, `mypy`, `pytest` in one `make check` (and a GitHub Actions workflow, so the public repo shows a green check).

## 7. README outline
1. What it does (one paragraph + screenshot/GIF of the chat)
2. Quick start: `.env.example` -> `.env`, `uv sync` / `pip install`, `make run`, open http://localhost:8000
3. Example conversation (the four brief questions + a follow-up)
4. How it works (diagram, link to docs/design.md)
5. Scoring methodology (summary + link)
6. Data sources, freshness and limitations
7. Assumptions and scope
8. Tests (`make check`)
9. What I would do next (route-level data, gate inventory, FAA capacity benchmarks, evals in CI, auth, deployment)
10. Scaling to many users and use cases: an AI gateway (per-tenant rate limits, model routing and fallback, cost
    tracking), a queue for long batch work (nightly scoring of every US airport), an orchestrator only when flows become
    long-running, and OpenTelemetry traces per agent run. Kept as text, not built.
11. Taking it to a client: how this pilot becomes a production tool (analyst workflow, data contracts, validation of the
    scoring with the investment team, success metrics such as time-to-shortlist)

## 8. Delivery phases
Ordered by importance: phases 1-5 deliver everything the brief requires; 6-9 add depth. Each phase ends with green
checks (`make check`) and a working build, so the work can stop after any phase and still be coherent.

| Phase | Delivers | Done when |
|---|---|---|
| 0. Foundation | Python project (uv), lint/type/test tooling, Makefile, CI, `.env.example`, README skeleton | `make check` passes in CI on an empty package |
| 1. Data snapshot | Ingestion for T-100, On-Time, DOT airfare, FAA boardings, OurAirports; Parquet snapshot + provenance manifest, committed so the app runs without network access | `make refresh` rebuilds the snapshot; tests run offline on fixtures |
| 2. Analytics and scoring | KPIs, expansion score with sensitivity check, congestion index, long-haul share, unmet demand; a CLI that answers the four questions without any LLM | Hand-computed tests pass; the CLI prints all four answers |
| 3. Agent | Tool registry, OpenAI tool-calling loop, conversation memory, grounding check, tracing (tokens, cost, latency) | Fake-LLM tests cover dispatch, follow-ups, errors and limits; a real run answers the four questions |
| 4. Chat app | FastAPI with streaming; Vite + React + TypeScript + shadcn/ui chat with result tables/charts from tool output and a trace panel | The four questions and a follow-up work in the browser |
| 5. Documentation | `docs/design.md` (scoring, trade-offs, where AI is used), ADRs, full README with example conversation | A reader can run it and understand every number |
| 6. Evals and baseline | Golden set: brief questions, follow-ups, out-of-scope and adversarial prompts. Each case runs twice: through the agent and through the same model with no tools (generic LLM baseline). Deterministic checks against the analytics ground truth: numeric accuracy, unsupported numbers, refusal when data is missing, latency, cost | `make eval` writes a comparison table; results committed |
| 7. Voice | Speech-to-text (OpenAI), text-to-speech (ElevenLabs, browser fallback), keys server-side only | Ask by voice, hear the answer |
| 8. MCP server | Same tools over MCP (stdio) | An MCP client lists and calls the tools |
| 9. Deployment | Container, infrastructure as code, hosted demo with access code, rate limits and spend caps | Only with explicit approval; demo reachable over HTTPS |

Git workflow: one branch per phase (`feature/<phase>`), small commits in Conventional Commits style, each commit
builds and passes checks. Nothing is pushed or published without approval.

## 9. Risks
| Risk | Mitigation |
|---|---|
| Reviewer has no LLM key | Hosted demo (keys stay server-side); the deterministic CLI needs no key; recorded example conversation in the README |
| Public APIs down during review | The app serves from the snapshot; only live FAA status degrades, with a clear message |
| LLM invents numbers | Prompt rule + eval check that every number in the answer exists in tool output |
| Data definitions disputed (long-haul, unmet demand) | Definitions are explicit, parameterised and stated in each answer |
