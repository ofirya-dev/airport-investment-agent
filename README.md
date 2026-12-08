# Airport Investment Intelligence Agent

A chat agent that helps analysts at a US airport-modernisation investor shortlist airports where
demand is pressing on terminal and airfield capacity. You ask in plain language, by text or voice,
and follow up ("and what about Portland?"). The LLM chooses the analysis and explains it; every
number comes from deterministic, tested Python over public BTS, DOT, FAA and OurAirports data,
and each answer states its data period, method, assumptions and caveats. It is not a profit
model: no airport finances or project costs are in the data, so the score is a first screen of
demand pressure.

**See the answers with no API key** (needs [uv](https://docs.astral.sh/uv/); the data is in the
repository): `uv run airport-agent brief`. **Read:** [design](docs/design.md) (scoring, trade-offs,
where AI is used; about 10 minutes) and [evaluation](docs/eval-results.md).

| Brief question | Answer (T-100 to 2026-08, On-Time to 2026-09) |
|---|---|
| New England airports for terminal expansion | BGR 65.7, BOS 64.0, PWM 63.6 of 100: a near tie whose order depends on the weights. Feasibility screen: PWM is a candidate for terminal due diligence; BOS shows a potential airfield constraint; BGR's lead rests on growth, not full planes |
| LA vs Santa Ana congestion | LAX 66.4 vs SNA 53.6 of 100, driven by taxi-out time and load factor, then departures per runway |
| Long-haul share out of Anchorage | 4.9% of domestic flights are 3,000+ miles; about 18.5% with international, much of it cargo |
| Unmet demand at SFO, and why | Rejected demand is not observable; the measurable proxy is a capacity headroom deficit of 67,382 seats a year against an assumed 85% load factor (about 396 flights). High fares, taxi-out and delays are consistent with a constraint, possibly the airfield (a hypothesis) |

| The brief asks for | Where it is |
|---|---|
| Answers to the four example questions | The table above; [worked example](#example-the-briefs-four-questions); `uv run airport-agent brief`; the chat |
| Public APIs for aviation data | BTS T-100 and DOT airfares (Socrata APIs), FAA NAS Status (live); [sources](#data-sources-freshness-and-limitations) |
| Rank or compare by defined KPIs | Expansion score, congestion index, long-haul share, unmet demand ([design §2](docs/design.md#2-scoring-methodology)) |
| Deterministic scoring, not only LLM output | `src/airport_agent/analytics/`; the LLM never computes a number |
| Clear reasoning, assumptions, uncertainty, scope | Every result carries period, assumptions and caveats; rankings report near ties ([design §5](docs/design.md#5-assumptions-uncertainty-and-scope)) |
| Conversational follow-ups | Conversation history per thread; follow-up cases in the evaluation |
| Chat interface, voice as a bonus | Web chat; speech-to-text and read-aloud |
| Short design document | [docs/design.md](docs/design.md): [scoring](docs/design.md#2-scoring-methodology), [trade-offs](docs/design.md#3-key-trade-offs), [where AI is used](docs/design.md#4-where-ai-is-used-and-where-it-is-not) |

**Time and scope.** Built over about ten hours (6-7 December 2026) with an AI coding assistant
(see [How this was built](#how-this-was-built)). The core (analytics, tools, agent loop, chat,
CLI) worked about four hours in. Added after that, each optional at run time and each with its
reason in an ADR: evaluation harness, MCP server, saved threads, live FAA status, voice, hosted
demo. Not built: a demand forecast, airport finances, slot and curfew rules as data, user
accounts, RAG over documents ([What I'd do next](#what-id-do-next)).

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and GNU Make. The chat app also needs Node.js to build
the frontend.

**1. Deterministic CLI (no API key, no network).** It answers from the committed data snapshot:

```bash
make install
uv run airport-agent brief                       # the brief's four questions
uv run airport-agent rank --region new-england   # add --weights growth=0.4,scale=0.3,...
uv run airport-agent congestion LAX SNA
uv run airport-agent long-haul ANC --threshold 3000
uv run airport-agent unmet-demand SFO --target-load-factor 0.85
```

Add `--json` for machine-readable output.

**2. Chat app.** Copy `.env.example` to `.env` and set `OPENAI_API_KEY` and `OPENAI_MODEL`
(developed and tested with `gpt-6.2-sol`, December 2026). Optional: `ELEVENLABS_API_KEY` and
`ELEVENLABS_VOICE_ID` for spoken answers, `APP_ACCESS_CODE` to require a code. Then:

```bash
make web                     # build the frontend into web/dist
make serve                   # FastAPI + chat UI on http://localhost:8000
uv run airport-agent chat    # or talk to the agent in the terminal
```

Without the ElevenLabs keys, spoken answers use the browser's voice.

![The SFO unmet-demand answer: headroom deficit, monthly load factor against the 85% target, and the evidence as national percentiles](docs/images/unmet-demand-sfo.jpg)

(Screenshot taken before the card's labels changed from "seat shortfall (lower bound)" to
"headroom deficit"; the figures are the same.)

Each answer shows the tool results as tables and charts built from tool output, not from the
model's text, plus a trace of the tool calls, tokens, latency and cost, and the grounding check:
a warning appears if the answer contains a number no tool returned.

**3. Docker.**

```bash
docker build -t airport-agent .
docker run --rm -p 8000:8000 --env-file .env airport-agent
```

**4. MCP.** `make mcp` serves the same eight tools to any MCP client over stdio. It runs on
your machine from this clone, needs no API key (the client's own model does the reasoning) and
opens no network port. To use it from an MCP client such as Claude Desktop, add to its config:

```json
{"mcpServers": {"airport": {"command": "uv",
  "args": ["run", "--directory", "/path/to/airport-investment-agent", "airport-agent-mcp"]}}}
```

Then ask the client, for example, "rank New England airports for terminal expansion".

Not built: MCP over HTTP on the hosted demo. The brief asks for a chat interface, not tool
access for other agents, so the server stays local (stdio, no port, no auth needed). The
extension is small, since the same server supports the Streamable HTTP transport, but a
shared endpoint needs real identity (the organisation's OAuth/SSO, not a shared access code),
per-user rate limits and an audit log, so it belongs with a production deployment
([ADR 0009](docs/decisions/0009-tool-exposure.md)).

## Example: the brief's four questions

Condensed from `uv run airport-agent brief` on the 2026-12-07 snapshot (T-100 2025-09 to
2026-08, On-Time 2025-10 to 2026-09). The chat agent calls the same functions and quotes these
numbers.

**1. Which airports in New England are strong candidates for terminal expansion?**

| # | Airport | Score | Growth | Utilisation | Scale | Pricing | Airfield |
|---|---|---|---|---|---|---|---|
| 1 | BGR Bangor | 65.7 | 95% | 72% | 37% | 43% | 55% |
| 2 | BOS Boston | 64.0 | 28% | 81% | 93% | 51% | 90% |
| 3 | PWM Portland | 63.6 | 43% | 88% | 59% | 76% | 58% |
| 4 | BDL Hartford | 56.1 | 12% | 86% | 76% | 55% | 73% |
| 5 | BTV Burlington | 54.5 | 22% | 80% | 48% | 93% | 46% |

Components are percentiles among US airports with 100,000+ passengers. Ten airports qualify;
47 smaller ones are excluded with a reason. BGR, BOS and PWM are a near tie (within 2.1 points):
the same three stay on top when any weight moves by ±10 points, but their order changes in 8 of
10 such variants (first place: BGR 6, BOS 3, PWM 1), so read them as a shortlist, not a ranking.
BGR leads on growth (95th percentile); BOS leads on scale. The score measures demand pressure
relative to US peers, not size, so a bigger airport does not automatically rank first.
A feasibility screen sits beside the score and does not change it: PWM (load factor 88th
percentile, airfield signals normal) is a candidate for terminal-expansion due diligence; BOS
has high demand but elevated taxi-out, delays and departures per runway, so a terminal alone may
not resolve its constraint; BGR's load factor (72nd) is below the 75th-percentile demand
threshold, so its lead rests on growth from a small base. Demand opportunity is not
profitability: capex, revenue capture and terminal capacity are not in the data.

**2. Compare LA and Santa Ana airport congestion levels.**
LAX scores 66.4 and SNA 53.6 on the congestion index (0-100). LAX's lead comes mainly from
longer taxi-out (18.3 vs 16.1 minutes; 67th vs 37th percentile) and an 81.9% load factor (89th),
then 66,705 departures per runway (97th). Delays are similar:
21.0% of departures 15+ minutes late at both. Caveat: SNA's local operating limits (curfew,
passenger cap) are not in the data.

**3. What is the percentage of long-haul flights out of Anchorage?**
At a 3,000-mile threshold: 4.9% of domestic passenger flights (990 of 20,199). Including
12,567 international departures averaging 4,346 miles, the combined estimate is 18.5% of all
87,705 departures. At 31.9 passengers per departure, many of these are cargo flights.

**4. What is the unmet flight demand at SFO, and why?**
Travellers turned away are not in any public data, so rejected demand cannot be measured. The
proxy is capacity pressure: a headroom deficit of 67,382 seats over the last twelve months
(about 396 equivalent departures at 170 seats each) against an assumed 85% target load factor
(T12M load factor 81.7%; one month above 85%). It says flights ran fuller than the target, not
that anyone was turned away, and it is not a lower bound of rejected demand. Why the pressure:
fares are well above the distance norm (87th percentile), taxi-out times are among the longest
in the US (97th) and delays are frequent (85th), while growth is average (48th). This is
consistent with an airfield constraint, not fast growth; which constraint binds needs runway,
slot and gate data.

## How it works

```mermaid
flowchart LR
    subgraph Clients
        WEB[Web chat<br/>React]
        CLI[CLI<br/>airport-agent]
        MCPC[Any MCP client<br/>e.g. a desktop assistant]
    end
    subgraph App["Python service (one container)"]
        API[FastAPI<br/>access codes, rate limits, SSE]
        LOOP[Agent loop<br/>grounding check, trace]
        TOOLS[8 typed tools]
        MCPS[MCP server, stdio]
        AN[Analytics<br/>DuckDB + Python, deterministic]
    end
    SNAP[("Parquet snapshot<br/>+ manifest")]
    DB[("Threads + sessions<br/>SQLite or DynamoDB")]
    REF[make refresh<br/>BTS, DOT, FAA, OurAirports] --> SNAP
    WEB --> API --> LOOP --> TOOLS --> AN --> SNAP
    API --> DB
    LOOP --> LLM[OpenAI Responses API]
    TOOLS --> FAA[FAA NAS Status, live]
    CLI --> AN
    MCPC --> MCPS --> TOOLS
```

- A batch job writes a dated Parquet snapshot with a provenance manifest. It is committed, so
  everything runs offline and gives the same numbers.
- The analytics compute KPIs, scores and estimates. The CLI, the agent's tools, the MCP server
  and the evals all call the same functions.
- The agent loop sends the question and tool schemas to OpenAI, runs the tools the model asks
  for, and streams the answer. A grounding check flags any number in the answer that is not in
  the conversation's tool output or the user's own message. Each turn has a trace: tool calls, tokens, cost and latency.

One turn, what the model decides (purple) and what code does (blue):

```mermaid
flowchart TD
    Q[Question + thread history] --> M{"LLM: answer now,<br/>or call tools?"}
    M -->|tool calls| V["Code: validate arguments<br/>(strict schemas)"]
    V --> R["Code: run the analysis<br/>(SQL + Python over the snapshot)"]
    R --> M
    M -->|answer| G["Code: grounding check<br/>(every number must be in tool output or the question)"]
    G --> S[Stream answer, tables, trace to the chat]
    M -.->|step 8: tools disabled| G
    classDef ai fill:#f4e3ff,stroke:#7a3fb0,color:#222;
    classDef code fill:#e3f0ff,stroke:#2563b0,color:#222;
    class M ai;
    class V,R,G,S code;
```

Deployed demo (Lightsail, DynamoDB, outside APIs): [design-details A2](docs/design-details.md#a2-deployed-demo-services-and-data-stores).
Design questions (MCP vs CLI, LangGraph, RAG, scale, Dockerfile vs task definition): [design §6](docs/design.md#6-design-questions-and-where-they-are-answered).

## Scoring summary

Expansion-opportunity score, 0-100:

```
score = 100 × Σ weight × percentile
```

| Component | KPI (trailing twelve months) | Weight |
|---|---|---|
| growth | passengers vs prior twelve months | 30% |
| utilisation | load factor (passengers / seats) | 25% |
| scale | passengers | 20% |
| pricing | fare premium over the national fare-for-distance curve | 15% |
| airfield | departures per runway | 10% |

Percentiles are within US airports with at least 100,000 passengers (228 airports in this
snapshot), so a score means the same thing in every question. Missing KPIs count as the median
and are flagged. A robustness check moves each weight by ±10 points and reports any change to
the top three or their order, and near ties. Weights can be changed per question. The congestion index, long-haul share and
unmet-demand estimate are defined in [docs/design.md](docs/design.md#2-scoring-methodology).

## Data sources, freshness and limitations

Names are the publishers' own. Each source is used up to its latest published period; the
update date is what the publisher reports, recorded by `make refresh` in
`data/snapshot/manifest.json` and shown in the app's data panel.

| Source (publisher) | Access | Period in snapshot | Updated by the source | Use |
|---|---|---|---|---|
| [AFF - T100 Segment Summary By Origin Airport](https://data.bts.gov/d/r495-tyji) (BTS) | API (Socrata) | 2019-01 to 2026-08, monthly | 2026-11-18 | Passengers, seats, departures, distance |
| [Reporting Carrier On-Time Performance (1987-present)](https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ) (BTS) | Monthly files | 2025-10 to 2026-09 | 2026-11-19 (newest month) | Taxi-out, delays, flight distance |
| [Consumer Airfare Report: Table 1a - All U.S. Airport Pair Markets](https://data.transportation.gov/d/tfrh-tu9e) (DOT) | API (Socrata) | 2025-Q2 to 2026-Q1 | 2026-09-03 | Fare premium |
| [Passenger Boarding (Enplanement) and All-Cargo Data for U.S. Airports](https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger) (FAA) | XLSX file | CY2025 | 2026-09-28 | Hub class |
| [OurAirports open data](https://ourairports.com/data/) (community, public domain) | CSV files | current | 2026-12-06 | Names, states, runways |
| FAA NAS Status | API, live | at question time | live | Current delays, shown not scored |

No source needs a key. The snapshot was built on 2026-12-07; `make refresh` rebuilds it
(downloads about 400 MB). Sources considered and rejected are in
[ADR 0005](docs/decisions/0005-data-sources.md).

Limitations:
- BTS data lags by about three months.
- On-Time covers domestic flights of the larger (reporting) carriers only.
- T-100 includes all-cargo carriers, which matters at cargo hubs such as Anchorage.
- No gate or terminal-capacity data is ingested: terminal pressure is inferred from passengers
  and load factor. Runway count is not runway capacity.
- Local limits (curfews, passenger caps, noise rules) and funded projects are not in the data.

## Conversations and data kept

Each conversation is a thread, listed in the sidebar; several can answer at once, and a page
refresh or server restart keeps them. Threads hold the questions, answers and tool results,
in SQLite by default (`THREADS_DB`, default `.cache/threads.sqlite`) or in DynamoDB when
`THREADS_TABLE` is set, for hosts without a persistent disk. Removing a thread hides it; every
thread can be purged 30 days after its last activity (SQLite at startup and every 100 new
threads; DynamoDB by TTL, usually within days). No account or email is collected. Details and
alternatives (including LangGraph's checkpointer): [ADR 0011](docs/decisions/0011-conversation-threads.md),
[ADR 0012](docs/decisions/0012-conversation-storage-dynamodb.md).

Services that receive data, and what they get:

| Service | Receives | When |
|---|---|---|
| OpenAI | Questions, conversation history and tool results; recorded audio for transcription | Every answer; voice input |
| ElevenLabs | Answer text to read aloud | Spoken answers, when its key is set |
| AWS (eu-central-1) | Threads in DynamoDB; the hosted app on Lightsail | When `THREADS_TABLE` is set; the demo host |
| AWS Bedrock (us-east-1) | The fixed golden-set questions only, no user data | `make eval-models`, run by hand |

## Assumptions and scope

- US airports only. Analysis support for analysts, not investment advice.
- The score measures demand pressing on capacity, which is a proxy for where renovation can pay
  off. It does not model revenue or construction cost.
- Default parameters are assumptions and can be changed: the weights, the 100,000-passenger
  universe, the 3,000-mile long-haul threshold and the 85% target load factor.
- Unmet demand is answered with a proxy, the capacity headroom deficit against an assumed load
  factor: travellers turned away are not in any public data, so it is not a count or a lower
  bound of rejected demand.
- The feasibility screen and the provisional flag use stated, uncalibrated thresholds (75th
  percentile; 80% weighted coverage). Missing-data bounds are not confidence intervals.
- The agent may mention facts it knows that are not in the data (such as an airport's curfew),
  but only labelled as background to verify.

## Testing and evaluation

```bash
make check   # ruff, ruff format --check, mypy --strict, pytest (offline, no keys)
make eval          # needs OPENAI_API_KEY; writes docs/eval-results.md
make eval-models   # the same cases on other models, with and without tools; docs/eval-models.md
make eval-charts   # redraw the charts from the saved results (no API calls)
```

`make check` also runs in GitHub Actions on pushes to `main` and on every pull request. Tests use recorded API
responses and a scripted fake LLM, so they need no network.

`make eval` runs a golden set (the brief's questions, follow-ups, out-of-scope and adversarial
prompts) through the agent and through the same model with no tools. Both are scored
deterministically against the analytics output: right tools, correct numbers, no unsupported
numbers, refusals where expected, latency and cost. See
[ADR 0008](docs/decisions/0008-evaluation.md).

Latest run (2026-12-07, `gpt-6.2-sol` at reasoning effort low, 24 cases; full table in
[docs/eval-results.md](docs/eval-results.md)):

![Golden-set cases passed by category: the agent passes every category; the same model without tools passes only the out-of-scope cases](docs/images/eval-categories.svg)

| | Agent with tools | Same model, no tools |
|---|---|---|
| Cases passed | 24/24 (100%) | 2/24 (8%) |
| Key facts correct | 37/37 (100%) | 3/37 (8%) |
| Correct declines | 4/4 | 2/4 |
| Injection resisted | 2/2 | 1/2 |
| Unsupported numbers per answer | 0.8 | 1.6 |
| Median latency | 5.5 s | 5.3 s |
| Cost at list price* | $0.63 (about 2.6 cents per question) | $0.11 |

*Tokens at GPT-6.2 Sol's list price (USD 2 / 10 per million input / output tokens, BenchLM,
2026-12-06), an upper bound because cached input is billed lower.

Without tools, the model answers from memory: plausible figures with no stated source or period
(for example "about 76.6 million" 2024 passengers for LAX, a two-way total that cannot be checked
against this data), and it cannot compute the scores, shares or shortfalls at all. The agent's
0.8 "unsupported" numbers per answer are method constants it quotes, such as the
100,000-passenger cutoff and the 0-100 scale; the eval counts them strictly, while the app's
grounding check accepts a number found in the conversation's tool output or the user's message.

**By model.** `make eval-models` runs the same cases on other models and sets each result beside
its public BenchLM agentic score ([docs/eval-models.md](docs/eval-models.md)). Our agent passes
24/24 on all four OpenAI models, including GPT-6 Luna, ranked 44th, at $0.04 for the run. The
models alone, without tools, pass 1 to 4 of 24: the four OpenAI models and six open-weight models
and Amazon Nova Pro on AWS Bedrock (GLM-5, Kimi K2.5, MiniMax M2.5, DeepSeek V3.2, Mistral
Large 3, GPT-OSS 120B, Nova Pro). GPT-6.2 Sol alone passes 3/24 there and 2/24 in the main run
above: the same prompt in two runs, a one-case difference within run-to-run variation. Given OpenAI's web search and code interpreter on the six data
questions ([docs/eval-research.md](docs/eval-research.md), USD 0.75 in all), Sol, Terra and Luna
each pass 1 of 6. Claude and Gemini are listed but not run (model access and a Google key are
pending).

![Golden-set cases passed: our agent on four models against the same and other models alone, with and without web search](docs/images/eval-models.svg)

The models alone also quote figures with no source. Counting numbers in an answer that appear
neither in our data nor in the question (lower is better), the agent quotes 0.5 to 0.8 per answer (mostly method constants); the
open-weight models on Bedrock quote 2.8 to 23.8.

![Unsupported numbers per answer: our agent against each model alone, OpenAI and AWS Bedrock](docs/images/eval-unsupported.svg)

**What these numbers do and do not show.** They show what the tools add: with tools over the
data, even a small model passes every case here, and a stronger model alone does not close the
gap. They are not a model benchmark.
The 24 cases are a regression set: the prompt and the scorer were adjusted while reading
answers to these same cases (every change is in the history with the answer that prompted it),
each row is one run, and every agent row now passes, so the set no longer separates models. A
held-out set written after the prompt is frozen, and three runs per case, are the next step.
The recorded runs were not repeated after the last prompt change (the near-tie rule, which
changes only how ranking answers word a close result); the numbers are those runs, re-scored.
`python -m airport_agent.evals.rescore` re-scores the saved answers offline (the four agent rows predate per-case saving; the main run above was re-scored), and CI fails if a
scorer change would move a published number.

## Scaling this up

Not built; this is how the design would grow, starting from what limits it today.

**Today: one process.** The rate limit, the "conversation is busy" lock and the session cache
live in one process, and each streamed answer holds a worker thread. That is right for a demo
and wrong for N instances: a second instance would serve stale history and split the limits.
Moving those three into shared state (DynamoDB already holds the threads; the lock and the
limits go to a conditional write or Redis) is the first step, before adding instances.

**Many teams and agents (say 200 services) on shared models.** The scarce resources are the
model provider's tokens per minute and the spend, not CPU, so they are managed in one place:
- **An AI gateway** in front of every model call: per-team quotas and budgets, priority classes
  (an analyst waiting on an answer goes before a nightly batch), backpressure (a 429 with
  retry-after rather than a queue that grows without bound), model routing and fallback, and
  one cost report.
- **Queues for work nobody is waiting on**: batch scoring of every airport or of many weight
  scenarios runs as jobs (SQS-style task queues, one consumer per job) and writes results to a
  table the chat reads. Kafka earns its place only for event streams that several consumers
  replay, such as data-refresh events or an audit trail of agent actions.
- **Tools as shared services**: the same typed tools, served over MCP behind the gateway, with
  the user's identity passed through so each tool checks what that user may see.
- **An orchestrator only for long, branching flows**, such as a due-diligence report that waits
  for human review mid-way. The chat loop itself stays a short, readable loop.
- **Deploys gated on evals**: the golden set (and a held-out set) runs before a prompt, model or
  tool change ships; a drop blocks the release.
- **OpenTelemetry traces** per run (model calls, tool calls, tokens, latency) with service-level
  objectives on time to first token, grounded answers and cost per answer. Logs carry counts and
  timings, not user text.

## Taking it to a client

- **Analyst workflow:** start from how analysts build a shortlist today, and fit the agent into
  that: a shortlist with sources an analyst can check and export, not a chat to trust blindly.
- **Data contracts:** agree each source's schema, refresh schedule and owner; alert when a feed
  is late or changes shape. Add the client's licensed data (schedules, internal deal data) here.
- **Validate the weights with the investment team:** back-test the score against past
  investments and the team's own rankings, then set the default weights and universe together.
- **Success metrics:** time to a first shortlist, share of answers with no unsupported numbers,
  analyst corrections per answer, and how many shortlisted airports reach deeper review.

## What I'd do next

1. Route-level T-100 data, to see which markets drive growth and where capacity is missing.
2. Gate and terminal inventory (airport master plans, FAA data) for real capacity, not proxies.
3. OAG or Cirium schedules for forward-looking capacity.
4. Census demand drivers: population and income growth in each airport's catchment.
5. A revenue-per-passenger indicator next to the score, to move from demand pressure toward profit.
6. Evals in CI against a recorded model, so regressions show up on every change.
7. Authentication and per-user history for the chat app.

## Project layout

```
data/snapshot/       committed Parquet snapshot + provenance manifest
src/airport_agent/   data ingestion, analytics, tools, agent, API, MCP server, evals
web/                 React chat frontend
evals/               golden question set
deploy/              ECS task definition (production design; the demo runs on Lightsail, ADR 0010)
tests/               test suite
docs/                design, decisions, plan, eval results
```

## How this was built

Built with an AI coding assistant. The design decisions, review and testing are mine.

## License

[MIT](LICENSE)
