# Design details (appendix to design.md)

Date: 2026-12-07. Detail for [design.md](design.md): data flow, formulas, worked answers, grounding
rules, runtime limits. Numbers are from the snapshot built 2026-12-07 (T-100 2025-09 to 2026-08,
On-Time 2025-10 to 2026-09, DOT airfare 2025-Q2 to 2026-Q1); `uv run airport-agent brief` reproduces them.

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
  coverage, row count and SHA-256 per table ([data.md](data.md#sources-and-freshness); decisions §4).
- **Tools:** `resolve_airports`, `list_region_airports`, `airport_profile`, `rank_airports`,
  `compare_congestion`, `long_haul_share`, `unmet_demand`, `live_airport_status`: Pydantic inputs as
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
  context; items expire 30 days after the last write (decisions §11-12). Each code sees only its threads.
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

**Missing data and flags.** Airports under 100,000 passengers are excluded with the reason. A
missing KPI counts as the median and is flagged, with **missing-data score bounds** (the missing
components at the 0th and 100th percentile, not a confidence interval) and the weighted evidence
coverage; under 80% the score is provisional. DOT fare data covers 144 of the 228 universe
airports, so pricing is neutral for the other 84 (ORH in New England; ANC). Under 30 passengers
per departure is flagged, as freighters or small aircraft inflate departure measures (ACK, 13.0);
ANC, at 31.9, is just above the line.

**Robustness and near ties.** Each weight moves by ±10 points (renormalised): ten variants. The
result reports those that change the top three or their order, first places, and a **near tie**
when top-three airports are within 3 points of the leader. New England: BGR 65.7, BOS 64.0 and PWM
63.6 are a near tie; the order changes in 8 of 10 variants (first place BGR 6, BOS 3, PWM 1); the
set never changes: BGR on growth from a small base (477,626 passengers), BOS on scale and airfield
use, PWM balanced. The prompt says never to call the order stable (no eval case checks it yet).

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
- The earlier estimate (4.9% applied to all domestic departures, plus international by average
  distance) gave 18.5%, missing the long domestic freighter routes; it is now only the labelled
  fallback when route data is missing.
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

Summing monthly deficits keeps peak-month pressure from being averaged away; it is a
capacity-pressure proxy, not an estimate or a lower bound of rejected demand. SFO: T12M load
factor 81.7%, one month above 85%, a deficit of 67,382 seats, about 396 equivalent departures at
170 seats (about one a day, 0.2% of its 32.5 million T12M seats). At 80%
(`uv run airport-agent unmet-demand SFO --target-load-factor 0.80`) nine months are above it: 850,127 seats, about 4,997
departures. Evidence percentiles (fixed text: "high" at the 75th or above, "low" at the 25th or
below): load factor 87th, fare premium 87th, taxi-out 97th, share delayed 15+ minutes 85th, growth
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
latency and headroom; Luna is next after a held-out set and repeat runs (decisions §2,
[evaluation.md](evaluation.md)). `temperature` is sent only when set (reasoning models reject it).
The loop speaks the OpenAI Responses API through an `LLMClient` interface; a second provider would
be a second adapter, not built.

The evaluation is deterministic, not LLM-as-judge: the truth is a number the analytics compute, so
checks are exact, cheap and repeatable; explanation quality is reviewed by reading answers. Both
no-tools runs of GPT-6.2 Sol use one neutral prompt (`evals/baseline.py`): 2/24 in [eval-results.md](eval-results.md),
3/24 in the 2026-12-07 comparison (effort default vs low; one run each, within run-to-run variation).

## Beyond the brief (optional)

Not built and not needed to grade the brief.
### F. If RAG were added (not built)

One more tool over master plans and FAA capital-programme documents (airport, year and type as
metadata); answers cite passages; grounding tells tool numbers from quoted ones; retrieval gets its
own evaluation (recall, citation faithfulness). Retrieved text is untrusted input.

### G. Scaling out (not built)

Rate limit, busy lock and session cache move from one process to shared state first (DynamoDB
holds threads; lock and limits via a conditional write or Redis). For many teams and agents (say
200 services) on shared models, tokens per minute and spend are scarce: an AI gateway (per-team
quotas, priority classes, a 429 with retry-after, model routing and fallback, one cost report);
SQS-style queues for batch scoring, Kafka only for replayed event streams; the typed tools over MCP
with the user's identity; an orchestrator only for long, branching flows (a due-diligence report
awaiting review); deploys gated on evals; OpenTelemetry traces with service-level objectives.

### H. Build and run

The multi-stage, non-root `Dockerfile` builds the image (frontend and snapshot baked in, secrets at
run time); the ECS task definition in `deploy/`, not deployed, says how it runs (0.5 vCPU, 1 GB, port
8000, `/api/health`, SSM Parameter Store, a task role limited to the conversations table). The demo
runs the image on Lightsail: an hour to set up, about USD 7 a month, but plain environment-variable
keys, no WAF, one small node ([decisions §10](decisions.md#10-hosting), [deploy/README.md](../deploy/README.md)).

### I. Taking it to a client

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
