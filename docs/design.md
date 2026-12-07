# Design: Airport Investment Intelligence Agent

Date: 2026-12-06. Snapshot: built 2026-12-07 (T-100 to 2026-08, On-Time to 2026-09).

The agent helps an airport-modernisation investor find US airports where terminal or capacity
investment is most likely to pay off. It answers in plain language, but every number in an answer
comes from deterministic Python over public data. This document covers the architecture, the
scoring methodology, where AI is and is not used, the trade-offs, and the limits of the result.
Individual decisions, with the options considered, are in [docs/decisions/](decisions/).

## Summary

- **What it does.** A chat agent answers questions about US airports (rank a region, compare
  congestion, long-haul share, unmet demand) and explains each answer with its evidence,
  assumptions and data period. Follow-ups stay in the conversation.
- **How.** Public data (BTS T-100 and On-Time, DOT airfares, FAA boardings, OurAirports) is
  pulled by a batch job into a dated, committed snapshot. Deterministic analytics compute every
  KPI; eight typed tools expose them; an LLM chooses the tools and writes the answer.
- **Scoring.** Five KPIs (growth, utilisation, scale, pricing, airfield intensity), each a
  national percentile among the 228 US airports with 100,000+ passengers, weighted 30/25/20/15/10
  into a 0-100 score. Weights are editable per question; a robustness check moves each by ±10
  points. Congestion, long-haul share and unmet demand have their own stated formulas (§2).
- **Where AI is used.** Understanding the question, resolving names, choosing tools and
  arguments, and writing the explanation. Never for numbers: code checks that every number in an
  answer appears in the conversation's tool output or the user's own message (§3).
- **Key trade-offs.** Free, citable summary data over commercial schedules; demand pressure as
  the proxy for profit, since no public data covers revenue or construction cost; a small set of
  tested tools over text-to-SQL; an own short agent loop over a framework (§4).
- **Limits.** No gate or terminal capacity data; On-Time covers domestic flights of reporting
  carriers only; BTS lags about three months; local limits (curfews, caps) are not in the data
  (§5).
- **Evidence.** On the 24-case evaluation the agent passes 24/24 and the same model without
  tools passes 3/24; every expected value is computed by the analytics, not typed by hand
  ([eval results](eval-results.md), [by model](eval-models.md)).

## 1. Architecture

```mermaid
flowchart LR
    subgraph Ingestion["Ingestion (batch, make refresh)"]
        S1[BTS T-100 API]
        S2[BTS On-Time files]
        S3[DOT airfare API]
        S4[FAA boardings XLSX]
        S5[OurAirports CSV]
    end
    Ingestion --> SNAP[("data/snapshot<br/>Parquet + manifest.json")]
    SNAP --> AN["Analytics (DuckDB SQL + Python)<br/>KPIs, score, congestion,<br/>long-haul, unmet demand"]
    AN --> CLI[CLI: airport-agent]
    AN --> TOOLS["Tool registry<br/>8 typed tools"]
    FAA[FAA NAS Status API<br/>live, shown not scored] --> TOOLS
    TOOLS --> LOOP["Agent loop<br/>OpenAI tool calling<br/>+ grounding check + trace"]
    TOOLS --> MCP[MCP server]
    LOOP --> API["FastAPI<br/>SSE /api/chat, voice"]
    API --> UI["Web chat<br/>Vite + React"]
```

- **Ingestion** is a batch job (`make refresh`). It pulls the public sources, aggregates them
  (On-Time flights become route-month rows) and writes a dated Parquet snapshot with a
  `manifest.json`: source URL, API or file, coverage period, row count and SHA-256 per table.
  The snapshot is 3.3 MB and is committed, so the app, tests and evals run offline.
- **Analytics** reads the snapshot through DuckDB. It is pure and deterministic: the same
  snapshot always gives the same numbers. The CLI calls these functions directly.
- **Tools** wrap the analytics with typed Pydantic inputs and outputs: `resolve_airports`,
  `list_region_airports`, `airport_profile`, `rank_airports`, `compare_congestion`,
  `long_haul_share`, `unmet_demand`, `live_airport_status`. The FAA NAS Status call is the only
  network call at chat time.
- **Agent loop** is a short own loop over the OpenAI Responses API: send the conversation and
  tool schemas, run the tool calls the model asks for, repeat until it writes an answer. It
  streams events (tool call, tool result, reasoning summary, text, final) and keeps each
  conversation's history, saved after every turn (SQLite, or DynamoDB on the hosted demo).
- **API and UI**: FastAPI streams events to the browser over SSE. The React chat shows the
  answer, tables from tool output and a trace panel. Conversations are threads kept in the same
  store (ADRs 0011, 0012): a list in the sidebar, several answering at once, a progress line
  while working, and follow-up suggestions built from the last answer. Voice uses OpenAI speech-to-text and
  ElevenLabs text-to-speech, with the browser voice as fallback.
- **MCP server** exposes the same tool registry to any MCP client, so an analyst can use the
  deterministic tools from another assistant.

Ingestion is split from serving so answers are fast and reproducible, and the public APIs are
not called on every question. In production the snapshot would become a scheduled job writing
to a warehouse table.

## 2. Scoring methodology

### 2.1 KPIs

All KPIs use the trailing twelve months (T12M) ending at the latest month in each source, so
seasonality cancels out. For this snapshot: T-100 2025-09 to 2026-08, On-Time 2025-10 to 2026-09,
DOT airfare 2025-Q2 to 2026-Q1.

| KPI | Formula | Source |
|---|---|---|
| Scale | T12M passengers | T-100 |
| Growth | T12M passengers / prior T12M passengers − 1 (only if all 12 prior months exist) | T-100 |
| Utilisation | T12M passengers / T12M seats (load factor) | T-100 |
| Airfield intensity | T12M departures / open hard-surface runways (all open runways if none are hard) | T-100, OurAirports |
| Pricing power | Passenger-weighted mean of (market fare / expected fare) − 1, over the airport's markets. Expected fare comes from a national fit ln(fare) = a + b·ln(distance) over all markets | DOT airfare |

### 2.2 Expansion-opportunity score (0-100)

Each KPI is placed as a **percentile** within a reference universe: US airports with at least
100,000 passengers in the T12M (228 of the 1,052 airports with passenger traffic in this
snapshot). The percentile is the share of the universe below the value, with ties counting half.

```
score = 100 × Σ weight_k × percentile_k
```

| Component | Default weight | Why it matters for terminal investment |
|---|---|---|
| growth | 30% | Rising demand pays back new capacity |
| utilisation | 25% | Full planes mean demand is pressing on supply |
| scale | 20% | The revenue base a terminal serves |
| pricing | 15% | Fares above the distance norm suggest constrained supply |
| airfield | 10% | Departures per runway: how hard the airfield is used |

Weights are normalised to sum to 1, returned with every result, and can be overridden per
question. Each result lists every component's value, percentile and points, so an analyst can
see why an airport ranks where it does.

**Exclusions, imputation and flags.** Airports below 100,000 passengers are excluded with the
reason stated (terminal investment there is a different business). A missing KPI is set to the
median (percentile 0.5) and flagged; it is never silently dropped. In the New England ranking,
Worcester (ORH) has no fare data and is flagged. Airports with fewer than 30 passengers per
departure are flagged, because small aircraft or all-cargo flights then dominate and
departure-based measures overstate passenger activity (Nantucket, ACK, is flagged this way).

**Robustness check.** Each of the five weights is moved by −10 and +10 points (then the weights
are renormalised), giving ten variants. If any variant changes the set of the top three, the
result lists which change does it. For New England, the top three (BGR, BOS, PWM) is stable.

**Methodology change during the build.** The first draft normalised each KPI with min-max
within the airports being compared. This breaks for small sets: with two airports every KPI
becomes 0 or 1, and a score from one question cannot be compared with a score from another.
National percentiles fix both: a value reads as "higher than X% of comparable US airports",
whatever else is in the question.

### 2.3 Congestion index

The mean percentile, in the same universe, of five indicators: average taxi-out time, average
departure delay and share of departures 15+ minutes late (On-Time), departures per runway
(T-100 / OurAirports), and load factor (T-100). Equal weights, because there is no defensible
basis to rank one over another. Higher means more congested. Live FAA ground stops and delay
programs are shown next to the index but not scored, because a single moment is noisy.

Result for the brief: LAX 66.4, SNA 53.6. LAX's lead comes from departures per runway
(97th percentile) and load factor (89th); delays are similar at both.

### 2.4 Long-haul share

Long-haul has no single definition, so the threshold is a parameter (default 3,000 statute
miles). No source covers every flight, so two figures are reported separately:

- **Domestic, exact:** share of On-Time departures with distance ≥ threshold (reporting
  passenger carriers only).
- **International:** T-100 international departures (all carriers, cargo included) and their
  average distance.
- **Combined estimate:** (domestic share × domestic departures + international departures if
  their average distance ≥ threshold) / all T-100 departures.

For Anchorage: 4.9% of domestic flights (990 of 20,199); 12,567 international departures
averaging 4,346 miles; combined estimate 18.5% of 87,705 departures. At 31.9 passengers per
departure, many of these are freighters, and the answer says so.

### 2.5 Unmet demand (lower bound)

Spilled demand cannot be observed in public data. What can be measured is how far traffic runs
above a practical load-factor ceiling (default 85%):

```
shortfall = Σ over the 12 months of max(0, passengers_m / 0.85 − seats_m)
extra departures = shortfall / current seats per departure
```

Summing monthly shortfalls keeps peak-month pressure from being averaged away. The result is a
floor: travellers who never found a seat are not in the data. The "why" comes from evidence
percentiles: load factor, fare premium, taxi-out time, late-departure share and growth.

For SFO: T12M load factor 81.7%, one month above 85%, a shortfall of 67,382 seats (about 396
departures at 170 seats). The evidence explains why: fares (87th percentile), taxi-out time
(97th) and delays (85th) are high while growth is average (48th). This points to the airfield,
not fast demand growth, as the constraint.

## 3. Where AI is used, and where it is not

| The LLM does | Deterministic code does |
|---|---|
| Understand the question, including follow-ups ("and Portland?") | Every number, percentile, score and estimate |
| Resolve loose names with the resolver tool ("LA", "New England") | Name and region resolution logic (Census divisions) |
| Choose tools and arguments (weights, thresholds) | Validation of tool inputs (strict schemas) |
| Write the explanation, with assumptions and caveats from tool output | The grounding check on the final answer |

Two rules keep the answer honest:

- **Grounding check.** After the answer is written, code extracts every number in it and checks
  that each one appears in the tool outputs of that turn. The result (`ok`, unsupported numbers,
  how many were checked) goes with the answer, and the UI shows a warning if anything is
  unsupported.
- **Structural facts are background to verify.** The model may know facts that are not in the
  data, such as SNA's curfew and passenger cap. It may mention them, labelled as background to
  verify, never as computed results.

The model is chosen by configuration (`OPENAI_MODEL`). Each turn records model,
steps, tokens, estimated cost, latency and tool calls in a trace. The evaluation (see the
README) runs the same questions through the agent and through the same model with no tools, and
scores both against the analytics output.

There is no RAG. The questions are about structured statistics, which tool calls answer
exactly. RAG fits the next step: airport master plans and FAA capital programme documents, to
answer "is an expansion already funded?".

## 4. Key trade-offs

- **Public summary data over commercial schedules.** Free, reproducible and citable, but
  backward-looking and coarse. OAG or Cirium would add forward schedules and seat capacity.
- **Percentiles over absolute thresholds.** Easy to explain and comparable across questions,
  but relative: a high score means "more pressure than most US peers", not "will be profitable".
- **Demand pressure as the proxy for profit.** The score measures where demand presses on
  capacity, not money. A revenue-per-passenger indicator was planned (plan §4.6) and is not built.
- **Own agent loop over a framework.** The loop is short and fully visible; a framework would
  add indirection without a need for checkpoints or branching flows (ADR 0002).
- **Committed snapshot over live queries.** Deterministic demos, tests and evals, at the cost
  of data being as old as the last refresh.
- **Small, typed tool set over text-to-SQL.** Less flexible, but each tool's output is tested
  and carries its own assumptions (ADR 0003).

## 5. Assumptions, uncertainty and scope

- **Scope:** US airports with commercial traffic in BTS T-100. Analysis support for analysts,
  not investment advice.
- **Coverage gaps:** On-Time covers domestic flights of reporting carriers only. T-100 includes
  all-cargo carriers. There is no public gate or terminal capacity data, so terminal pressure is
  inferred from passengers and load factor. Runway count is not runway capacity.
- **Local limits are not in the data:** curfews, passenger caps, noise rules, funded projects.
- **Parameters are assumptions:** weights, the 100,000-passenger universe, the 3,000-mile
  long-haul threshold and the 85% load-factor ceiling are all editable and stated in results.
- **Freshness:** monthly BTS data lags by about three months; the snapshot is dated, and every
  result states its period.
- **Uncertainty is reported, not hidden:** imputed KPIs are flagged, the robustness check says
  whether the top three depends on the weights, and estimates (combined long-haul, unmet demand)
  are labelled as estimates or lower bounds.
