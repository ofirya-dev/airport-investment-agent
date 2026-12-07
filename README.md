# Airport Investment Intelligence Agent

<p align="center"><img src="web/public/art/hero.webp" alt="" width="560"></p>

An AI agent that helps analysts at a US airport-modernisation investor find airports where
terminal and capacity investment is most likely to pay off. You ask in plain language, by text
or voice ("Which airports in New England are strong candidates for terminal expansion?"), and
follow up ("and what about Portland?"). The LLM decides which analysis to run and explains the
result. Every number comes from deterministic Python over public US aviation data (BTS, DOT,
FAA, OurAirports), and each answer states its data period, method, assumptions and caveats.

Design and methodology: [docs/design.md](docs/design.md). Decisions and alternatives:
[docs/decisions/](docs/decisions/).

## The brief, and what is beyond it

| The brief asks for | Where it is |
|---|---|
| Answers to the four example questions | [Example](#example-the-briefs-four-questions), `uv run airport-agent brief` |
| Public APIs for aviation data | BTS T-100 and DOT airfares (Socrata APIs), FAA NAS Status (live); [sources](#data-sources-freshness-and-limitations) |
| Rank or compare by defined KPIs | Expansion score, congestion index, long-haul share, unmet demand ([design §2](docs/design.md#2-scoring-methodology)) |
| Deterministic scoring, not only LLM output | `src/airport_agent/analytics/`; the LLM never computes a number |
| Clear reasoning, assumptions, uncertainty, scope | Every result carries its period, assumptions and caveats; [design §5](docs/design.md#5-assumptions-uncertainty-and-scope) |
| Conversational follow-ups | Agent sessions per conversation; follow-up cases in the evaluation |
| Chat interface, voice as a bonus | Web chat; speech-to-text and read-aloud |
| Source code and a short design document | This repository; [docs/design.md](docs/design.md) opens with a one-page summary |

The core is the analytics, the tools, the agent loop and the plain chat. Beyond the brief, and
safe to skip when reviewing: the evaluation harness with a no-tools baseline, the MCP server,
saved conversation threads, live FAA delays, voice cost limits and read-aloud controls, the
hosted demo, and the artwork.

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

![The SFO unmet-demand answer: shortfall, monthly load factor against the 85% ceiling, and the evidence as national percentiles](docs/images/unmet-demand-sfo.jpg)

Each answer shows the tool results as tables and charts built from tool output, not from the
model's text, plus a trace of the tool calls, tokens, latency and cost, and the grounding check:
a warning appears if the answer contains a number no tool returned.

**3. Docker.**

```bash
docker build -t airport-agent .
docker run --rm -p 8000:8000 --env-file .env airport-agent
```

**4. MCP.** `make mcp` serves the same tools to any MCP client.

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
47 smaller ones are excluded with a reason. The top three is stable when any weight moves by
±10 points. BGR leads on growth (95th percentile); BOS leads on scale. The score measures demand
pressure relative to US peers, not size, so a bigger airport does not automatically rank first.

**2. Compare LA and Santa Ana airport congestion levels.**
LAX scores 66.4 and SNA 53.6 on the congestion index (0-100). LAX's lead comes from 66,705
departures per runway (97th percentile) and an 81.9% load factor (89th). Delays are similar:
21.0% of departures 15+ minutes late at both. Caveat: SNA's local operating limits (curfew,
passenger cap) are not in the data.

**3. What is the percentage of long-haul flights out of Anchorage?**
At a 3,000-mile threshold: 4.9% of domestic passenger flights (990 of 20,199). Including
12,567 international departures averaging 4,346 miles, the combined estimate is 18.5% of all
87,705 departures. At 31.9 passengers per departure, many of these are cargo flights.

**4. What is the unmet flight demand at SFO, and why?**
A lower bound of 67,382 seats over the last twelve months, about 396 extra departures at 170
seats each, against an 85% load-factor ceiling (T12M load factor 81.7%; one month above 85%).
Why: fares are well above the distance norm (87th percentile), taxi-out times are among the
longest in the US (97th) and delays are frequent (85th), while growth is average (48th). The
airfield, not fast growth, limits how many flights can be added.

## How it works

```
public APIs and files --(make refresh)--> Parquet snapshot --> analytics (DuckDB + Python)
    --> 8 typed tools --> agent loop (OpenAI tool calling) --> FastAPI (SSE) --> React chat
                      \-> MCP server
```

- A batch job writes a dated Parquet snapshot with a provenance manifest. It is committed, so
  everything runs offline and gives the same numbers.
- The analytics compute KPIs, scores and estimates. The CLI, the agent's tools, the MCP server
  and the evals all call the same functions.
- The agent loop sends the question and tool schemas to OpenAI, runs the tools the model asks
  for, and streams the answer. A grounding check flags any number in the answer that is not in
  that turn's tool output. Each turn has a trace: tool calls, tokens, cost and latency.

Details and a diagram: [docs/design.md](docs/design.md).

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
and are flagged. A robustness check moves each weight by ±10 points and reports whether the top
three changes. Weights can be changed per question. The congestion index, long-haul share and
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
- No public data on gates or terminal capacity: terminal pressure is inferred from passengers
  and load factor. Runway count is not runway capacity.
- Local limits (curfews, passenger caps, noise rules) and funded projects are not in the data.

## Conversations and data kept

Each conversation is a thread, listed in the sidebar; several can answer at once, and a page
refresh or server restart keeps them. Threads hold the questions, answers and tool results,
in SQLite by default (`THREADS_DB`, default `.cache/threads.sqlite`) or in DynamoDB when
`THREADS_TABLE` is set, for hosts without a persistent disk. Removing a thread hides it; every
thread is purged 30 days after its last activity. No account or email is collected. Details and
alternatives (including LangGraph's checkpointer): [ADR 0011](docs/decisions/0011-conversation-threads.md),
[ADR 0012](docs/decisions/0012-conversation-storage-dynamodb.md).

## Assumptions and scope

- US airports only. Analysis support for analysts, not investment advice.
- The score measures demand pressing on capacity, which is a proxy for where renovation can pay
  off. It does not model revenue or construction cost.
- Default parameters are assumptions and can be changed: the weights, the 100,000-passenger
  universe, the 3,000-mile long-haul threshold and the 85% load-factor ceiling.
- Unmet demand is a lower bound: travellers who never found a seat are not in any public data.
- The agent may mention facts it knows that are not in the data (such as an airport's curfew),
  but only labelled as background to verify.

## Testing and evaluation

```bash
make check   # ruff, ruff format --check, mypy --strict, pytest (offline, no keys)
make eval          # needs OPENAI_API_KEY; writes docs/eval-results.md
make eval-models   # the same cases on four models beside their BenchLM scores; docs/eval-models.md
```

`make check` also runs in GitHub Actions on every push and pull request. Tests use recorded API
responses and a scripted fake LLM, so they need no network.

`make eval` runs a golden set (the brief's questions, follow-ups, out-of-scope and adversarial
prompts) through the agent and through the same model with no tools. Both are scored
deterministically against the analytics output: right tools, correct numbers, no unsupported
numbers, refusals where expected, latency and cost. See
[ADR 0008](docs/decisions/0008-evaluation.md).

Latest run (2026-12-07, `gpt-6.2-sol`, full table in [docs/eval-results.md](docs/eval-results.md)):

| | Agent with tools | Same model, no tools |
|---|---|---|
| Cases passed | 13/13 (100%) | 1/13 (8%) |
| Key facts correct | 18/18 (100%) | 2/18 (11%) |
| Unsupported numbers per answer | 0.8 | 1.7 |
| Median latency | 5.6 s | 5.1 s |
| Cost at list price* | $0.32 (about 2 cents per question) | $0.06 |

*The run recorded tokens but no prices. Cost here is those tokens at GPT-6.2 Sol's list price
(USD 2 / 10 per million input / output tokens, BenchLM, 2026-12-06). Set
`OPENAI_PRICE_INPUT_PER_MTOK` and `OPENAI_PRICE_OUTPUT_PER_MTOK` to record it in each trace. The
model choice is in [ADR 0002](docs/decisions/0002-llm-provider-and-orchestration.md).

Without tools, the model answers from memory: plausible figures with no stated source or period
(for example "~76.6 million" 2024 passengers for LAX, a two-way total that cannot be checked
against this data), and it cannot compute the scores, shares or shortfalls at all. The agent's
"unsupported" numbers are method constants it quotes, such as the 100,000-passenger cutoff and
the 0-100 index scale.

The previous run (2026-12-06) had one agent failure: a follow-up about Portland, Maine gave the
right shortfall but the August load factor instead of the annual one the case checks. The
prompt now says what an unmet-demand answer must state, as it already did for rankings; the case
then passed in three separate runs and in this one. With one run per case, a single pass or fail
is not a measure of variance.

**By model.** `make eval-models` runs the same cases on four OpenAI models and sets each result
beside the model's public BenchLM agentic score ([docs/eval-models.md](docs/eval-models.md)):
Astra, Sol and Terra pass 13/13 (run cost $1.30, $0.32 and $0.15); Luna, ranked 44th, passes
12/13 and fails by answering about an airport that has no data instead of declining. The model
choice is in [ADR 0002](docs/decisions/0002-llm-provider-and-orchestration.md).

## Scaling this up

Not built; this is how the design would grow.

- **AI gateway** in front of the model provider: per-team rate limits and budgets, model routing
  and fallback, and cost reporting in one place.
- **A queue for batch scoring**: nightly scoring of every US airport, or many weight scenarios,
  runs as queued jobs and writes results to a table, so the chat reads results instead of
  computing them.
- **An orchestrator only for long-running flows**, such as a multi-step due-diligence report
  that waits for human review. The chat loop itself stays simple.
- **OpenTelemetry traces** per agent run (model calls, tool calls, tokens, latency), exported to
  the client's observability stack. Logs carry counts and timings, not user text.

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
