# Design details (appendix to design.md)

Date: 2026-12-07. Supporting detail for [design.md](design.md): the full data flow, exact
formulas, worked answers for the brief's four questions, the grounding rules, the runtime limits,
and how the design would be built, run and scaled. Numbers are from the snapshot built 2026-12-07
(T-100 2025-09 to 2026-08, On-Time 2025-10 to 2026-09, DOT airfare 2025-Q2 to 2026-Q1) and are
reproduced by `uv run airport-agent brief`.

## A. Data flow and runtime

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
    AN --> TOOLS["Tool registry<br/>9 typed tools"]
    FAA[FAA NAS Status API<br/>live, shown not scored] --> TOOLS
    TOOLS --> LOOP["Agent loop<br/>OpenAI tool calling<br/>+ grounding check + trace"]
    LOOP --> API["FastAPI<br/>SSE /api/chat, voice"]
    API --> UI["Web chat<br/>Vite + React"]
```

- **Ingestion** (`make refresh`, about 400 MB of downloads) pulls BTS T-100 and DOT fares through
  their Socrata APIs and BTS On-Time, FAA boardings and OurAirports as files. It aggregates
  On-Time flights into route-month rows and writes six Parquet files (3,222,445 bytes; 3,225,659
  with the manifest). `manifest.json` records source URL, API or file, coverage period, row count
  and SHA-256 per table. Ingestion is split from serving so answers are fast and reproducible and
  the public APIs are not called on every question; in production the snapshot would become a
  scheduled job writing to a warehouse table (decisions §4). Sources, access and update dates: [data.md](data.md#sources-and-freshness),
  "Data sources".
- **Tools:** `resolve_airports`, `list_region_airports`, `airport_profile`, `rank_airports`,
  `compare_congestion`, `long_haul_share`, `unmet_demand`, `live_airport_status`. Inputs are
  Pydantic models turned into strict JSON schemas; floats sent to the model are rounded to four
  decimals; long lists become a count plus a sample. A bad argument or a tool failure goes back
  to the model as data. FAA hub class is loaded and shown with each airport but is not used in
  the percentiles.
- **Agent loop** (`agent/core.py`, 265 lines): parallel tool calls in one response all run
  before the next model step. Events streamed to the client: tool call, tool result, reasoning
  summary, text delta, final (with the grounding result and the trace), error. The trace holds
  model, steps, input and output tokens, estimated cost, latency and tool calls; one log line per
  turn carries counts, not user text. The system prompt is static, so the prompt and tool list
  stay a cacheable prefix. A turn joins the history only when it completes.
- **Bounds:** at most 8 model steps a turn (the last with `tool_choice="none"`) and 4,000
  characters a message (2,000 through the web API). Requests use `store=False`: the app keeps the history and sends it each
  step, so the provider keeps no conversation state beyond its standard abuse-monitoring
  retention.
- **Sessions and threads:** history keeps every input item of past turns. Past 120,000
  characters the oldest tool outputs are replaced by a short marker (the model can call the tool
  again); if it is still over, the oldest whole turns are dropped, and at most 20 turns are
  kept. Threads are saved after every turn (SQLite locally, or
  DynamoDB when `THREADS_TABLE` is set, as on the demo) and can be purged 30 days after their last
  activity (SQLite at startup and every 100 new threads; DynamoDB by TTL; decisions §11-12).
- **API and UI:** FastAPI streams events over SSE to a React chat that shows the answer, tables
  and charts built from tool output (not from the model's text), the trace and the grounding
  result. Optional access code on every `/api` route except health (the static UI is public), plus an optional second code for
  reviewers that sees only its own conversations; per-client rate limit (default 20
  a minute); voice routes have a tighter limit (6 a minute) and a shared daily budget (20,000
  spoken characters, 200 transcriptions). Rate limits, the busy-conversation lock and the session
  cache are in memory, per process.

## A2. Deployed demo: services and data stores

```mermaid
flowchart LR
    U[Browser<br/>React chat] -->|HTTPS, X-Access-Code| LB[Lightsail container service<br/>public HTTPS endpoint]
    subgraph C["Container (one, image from ECR)"]
        API["FastAPI + uvicorn<br/>guard: access codes, rate limits<br/>SSE chat, threads, voice"]
        AG[Agent loop + 9 tools]
        SNAP[("Parquet snapshot<br/>baked into the image")]
        API --> AG --> SNAP
    end
    LB --> API
    API -->|threads, per access label| DDB[("DynamoDB table<br/>threads + agent sessions<br/>TTL 30 days")]
    AG -->|agent sessions| DDB
    AG -->|Responses API, store=false| OAI[OpenAI]
    API -->|speech to text| OAI
    API -->|text to speech| EL[ElevenLabs]
    AG -->|live status, shown not scored| FAA[FAA NAS Status]
```

- **One container, no database server.** The analytics read the Parquet snapshot inside the image
  with DuckDB, so a question never waits on a public API. The only stored state is conversations:
  DynamoDB holds each thread (title, turns, access label) and the model context of each session,
  so a restart or a new deployment keeps them; every item expires 30 days after its last write.
  Locally the same interfaces use SQLite (decisions §11-12).
- **Who sees what.** Every `/api` route except health needs an access code. The main code and the
  optional reviewer code are separate users: each sees only the threads it started.
- **Secrets.** The OpenAI, ElevenLabs and AWS keys and the access codes are environment variables
  of the container service, never in the image or the repository. The AWS key belongs to an IAM
  user limited to that one table (`deploy/iam-task-role-policy.json` has the same actions for the
  ECS design, where SSM Parameter Store holds the secrets instead).
- **External calls per question:** the model provider on every step; FAA only when the live
  status tool runs; ElevenLabs only for read-aloud. The BTS and DOT APIs are called only by
  `make refresh`, never while serving.

## B. KPI formulas

| KPI | Formula | Source |
|---|---|---|
| Scale | T12M passengers (passengers departing the airport, all carriers, cargo carriers included) | T-100 |
| Growth | T12M passengers / prior T12M passengers - 1, only if all 12 prior months exist | T-100 |
| Utilisation | T12M passengers / T12M seats | T-100 |
| Airfield intensity | T12M departures / open hard-surface runways; all open runways if none is hard. Hard means a surface code in a fixed list (ASP, CON, PEM, BIT, ASPH, CONC, ASPHALT, CONCRETE), matched exactly | T-100, OurAirports |
| Pricing power | Passenger-weighted mean, over every DOT market the airport is an end of, of (market fare / expected fare) - 1. Expected fare comes from one national fit, ln(fare) = a + b ln(distance), over all markets | DOT airfare |

The percentile of a KPI is computed over the universe airports that have a value for it, so the
84 airports without fare data are outside the pricing percentile and get the neutral 0.5 in the
score. The congestion index instead averages only the indicators an airport has: three universe
airports (HVN, ILG, LAL) have no On-Time data, and their index rests on the two T-100 indicators.

**Why national percentiles.** The first draft normalised each KPI with min-max within the
airports being compared. With two airports every KPI becomes 0 or 1, and a score from one
question cannot be compared with a score from another. A national percentile reads as "higher
than X% of comparable US airports" whatever else is in the question.

## B2. Score details: missing data, robustness, feasibility

**Missing data and flags.** Airports under 100,000 passengers are excluded with the reason. A
missing KPI counts as the median and is flagged, and the result gives **missing-data score
bounds** (the score with the missing components at the 0th and 100th percentile) and the
weighted evidence coverage; under 80% coverage the score is marked provisional. The bounds show
how much a gap could move the score; they are not a confidence interval. This matters most for pricing: DOT fare data
covers 144 of the 228 universe airports, so the pricing component is neutral for the other 84
(ORH in New England; ANC). Under 30 passengers per departure is flagged, as freighters or small
aircraft then inflate departure measures (ACK, 13.0); ANC, at 31.9, is just above the line.

**Robustness and near ties.** Each weight moves by ±10 points (renormalised): ten variants.
The result reports those that change the top three or their order, first places, and a **near
tie** when top-three airports are within 3 points of the leader. New England: BGR 65.7, BOS 64.0
and PWM 63.6 are a near tie; the order changes in 8 of 10 variants (first place BGR 6, BOS 3,
PWM 1); the set of three never changes. Read it as three kinds of candidate: BGR on growth from a
small base (477,626 passengers), BOS on scale and airfield use, PWM balanced. The prompt tells the
agent to say the order depends on the weights and never to call it stable; no eval case checks
that wording yet.

**Feasibility screen, beside the score.** The score measures demand opportunity, and a busy
airfield raises it; but where runways or slots bind, a terminal alone may not help. Rather than
change the score, each ranked airport gets a screening status from the same percentiles:
*potential_airfield_constraint* (high demand, at least two of taxi-out, delays and departures
per runway at or above the 75th percentile), *investigate_terminal_expansion* (high demand
without that), *weak_demand_signal* (load factor below the 75th percentile and not both growth
and fare premium high) or *insufficient_evidence* (fewer than two airfield signals, or no load
factor). The thresholds are uncalibrated and stated with every result; missing data never reads
as favourable. New England: PWM, BDL and BTV are candidates for terminal due diligence, BOS has a
potential airfield constraint, and BGR's lead rests on growth while its load factor (72nd
percentile) is under the demand threshold. Keeping the score unchanged keeps rankings
comparable with earlier answers; the screen says what to check next. Neither estimates return:
capex, revenue capture and terminal capacity are not in the data.

**What the numbers can and cannot say.**
- **One-way passengers.** T-100 counts departing passengers, about half an airport's published
  total. Comparisons hold; totals look low.
- **Proxies.** Load factor shows full flown seats, not full gates, and can mean airlines holding
  capacity back. A fare premium can reflect weak competition. Runway count is not capacity.
- **Rejected demand is not observable.** The headroom deficit says flights ran fuller than an
  assumed target load factor, not that travellers were turned away; every passenger may have
  flown. It is a proxy, not an estimate or a lower bound of rejected demand.
- **Sensitive to parameters.** SFO's deficit is 0.2% of its seats, from one month above 85%;
  at an 80% target it is 850,127 seats. The "why" readings are fixed text by percentile, so "the
  airfield is the constraint" is a hypothesis, not a measured cause.

## C. The brief's four questions, worked

**1. New England, terminal expansion.** The answer is the terminal-fit shortlist: PWM, BDL and
BTV (candidates for terminal due diligence), then BOS (potential airfield constraint), HVN
(insufficient evidence), then BGR and the rest (weak demand signal). The demand score below is
its input. Ten airports qualify; 47 smaller ones are excluded with a reason. Component columns
are percentiles.

| # | Airport | Score | Growth | Utilisation | Scale | Pricing | Airfield |
|---|---|---|---|---|---|---|---|
| 1 | BGR Bangor | 65.7 | 95% | 72% | 37% | 43% | 55% |
| 2 | BOS Boston | 64.0 | 28% | 81% | 93% | 51% | 90% |
| 3 | PWM Portland | 63.6 | 43% | 88% | 59% | 76% | 58% |
| 4 | BDL Hartford | 56.1 | 12% | 86% | 76% | 55% | 73% |
| 5 | BTV Burlington | 54.5 | 22% | 80% | 48% | 93% | 46% |

Flags: ORH has no fare data (pricing set to the median); ACK has under 30 passengers per
departure. Weight variants that change the order of the top three (8 of 10; none changes its
membership): growth -10 (BOS, PWM, BGR), growth +10 (BGR, PWM, BOS), utilisation +10 (BGR, PWM,
BOS), scale -10 (BGR, PWM, BOS), scale +10 (BOS, PWM, BGR), pricing +10 (PWM, BGR, BOS), airfield
-10 (BGR, PWM, BOS), airfield +10 (BOS, BGR, PWM). BGR leads on growth (95th percentile), BOS on
scale (93rd); BGR is a non-hub with 477,626 T12M passengers, BOS a large hub with 20,984,982.

Feasibility screen (beside the score, does not change it): PWM (load factor 88th
percentile, airfield signals normal) is a candidate for terminal-expansion due diligence; BOS
has high demand but elevated taxi-out, delays and departures per runway, so a terminal alone may
not resolve its constraint; BGR's load factor (72nd) is below the 75th-percentile demand
threshold, so its lead rests on growth from a small base. Demand opportunity is not
profitability: capex, revenue capture and terminal capacity are not in the data.

**2. LAX vs SNA congestion.** Index LAX 66.4, SNA 53.6 (0-100).

| Indicator | LAX | SNA |
|---|---|---|
| Taxi-out, minutes | 18.3 (67th) | 16.1 (37th) |
| Departure delay, minutes | 15.4 (24th) | 15.7 (26th) |
| Departures 15+ min late | 21.0% (55th) | 21.0% (55th) |
| Departures per runway | 66,705 (97th) | 25,724 (84th) |
| Load factor | 81.9% (89th) | 79.3% (65th) |

LAX's lead comes mainly from taxi-out time and load factor, then departures per runway; delays
are similar. "LA" resolves
to LAX by traffic and the answer says so. SNA's settlement-agreement limits (12.2 million
annual passengers, 95 average daily departures, a night curfew) come from the sourced
constraints table and are stated beside the index, not in it. So the two are congested
differently: LAX on the airfield, SNA by regulation, which the index does not measure. Equal weights are used because there is
no defensible basis to rank one indicator over another. Live FAA ground stops and delay programs
are shown next to the index but not scored, because a single moment is noisy.

**3. Long-haul share out of Anchorage** (threshold 3,000 statute miles, a parameter).
- Domestic, exact for reporting passenger carriers: 990 of 20,199 On-Time departures = 4.9%.
- All carriers, counted route by route from T-100 segment records (2025-09 to 2026-08, 12 of 12
  months): 25,608 of 87,705 departures = 29.2%; passenger service (classes F, L) 1,081 of 40,214
  = 2.7%; cargo service (G, P) 24,527 of 47,491 = 51.6%; domestic 17.6%; international 98.7%.
  The route totals match the airport-level T-100 table exactly (87,705; 75,138 domestic; 12,567
  international), and a separate query over the raw files gives the same shares.
- The earlier estimate (the passenger carriers' 4.9% applied to all domestic departures, plus
  international departures by average distance) gave 18.5%: it missed the long domestic freighter
  routes. It remains only as the labelled fallback when route data is missing.
- The answer depends on the definition, so both common ones are reported: at 4,000 km
  (2,485 miles), 17.8% of domestic passenger flights, 9.5% of passenger-service departures and
  41.1% of all departures.
- At 31.9 passengers per departure many departures are freighters, and the answer says so. The
  score's under-30 flag does not fire at ANC, so its airfield component is inflated by cargo
  without a flag.

**4. Unmet demand at SFO, and why.** The answer leads with the why and gives the deficit as a
range over targets (80%, 85%, 90%: 850,127, 67,382 and 0 seats), because the figure depends on
the assumed target more than on anything measured.

```
headroom deficit      = sum over the 12 months of max(0, passengers_m / 0.85 - seats_m)
equivalent departures = deficit / current seats per departure
```

Summing monthly deficits keeps peak-month pressure from being averaged away. Rejected demand
(travellers turned away) is not in the data, so this is a capacity-pressure proxy against an
assumed target, not an estimate or a lower bound of rejected demand. SFO: T12M load factor
81.7%, one month above 85%, a deficit of 67,382 seats, about 396 equivalent departures at 170
seats (about one a day, 0.2% of its 32.5 million T12M seats). The figure depends heavily on the
target: at 80% (`uv run airport-agent unmet-demand SFO --target-load-factor 0.80`) nine months
are above it and the deficit is 850,127 seats, about 4,997 departures. Evidence percentiles:
load factor 87th, fare premium 87th, taxi-out 97th, share delayed 15+ minutes 85th, growth 48th.
Each reading is fixed text: "high" at the 75th percentile or above, "low" at the 25th or below.
High fares, taxi-out and delays with average growth are consistent with an airfield
constraint; which constraint binds (runways, slots, gates, airline choices) is not measured.

**Coverage.** On-Time covers domestic flights of reporting carriers only; T-100 includes
all-cargo carriers. Gate capacity and use, noise rules and funded projects are not in the data
(sourced gate counts for 10 airports are shown as evidence only); legal
limits only where the constraints table lists them (20 sourced rows: JFK, LGA, DCA, EWR, ORD,
LAX, SFO, SNA, DAL, LGB, SAN).

## D. Grounding rules (`agent/grounding.py`)

1. **Extraction.** A number is digits with optional thousands commas and decimals, an optional
   leading `$` or sign, and an optional unit (%, percent, pp, k, thousand, M, million, B,
   billion). Ordinal endings (87th) are dropped and the number kept.
2. **Ignored:** dates (YYYY-MM, YYYY-MM-DD), plain years 1900-2100, whole numbers up to 12
   without a unit (top 3, 5 indicators), and numbers glued to letters (T-100, Q3, B737).
3. **Evidence:** every number in the session's tool results (including numbers inside their
   text) and every number the user wrote, each also x100 and /100. At most 20,000 distinct
   numbers are kept per session; past that, later answers can only get more warnings.
4. **Matching** uses absolute values and the precision the answer shows: half a unit of the last
   digit (81.7 matches 81.65 to 81.75). Trailing zeros of a whole number count as rounding (400
   matches 396), capped at 2% of the value.
5. **Effect:** the check runs after the answer has streamed. The result (ok, unsupported
   numbers, numbers checked) is attached to the answer and shown in the UI; a failing check never
   withholds the answer. Blocking would mean holding the whole answer back until the check ends.

Known limit: membership, not binding. Swapping LAX's and SNA's values would pass, and a number
the user typed is accepted. A next version would bind (airport, metric, value) and mark user
numbers as user-asserted. The evaluation's scorer is stricter and separate (`evals/scorer.py`):
it checks expected values per airport and metric, and counts method constants the agent quotes
(such as the 100,000-passenger cutoff) as unsupported, which explains the agent's 0.8
"unsupported numbers per answer".

## E. Model choice and evaluation method

The model is set by `OPENAI_MODEL`; the docs use `gpt-6.2-sol` at reasoning effort low. Every
OpenAI model tried passed all 24 cases as the agent (four models, in the 2026-12-07 version's
model comparison), so the choice rests on cost, latency and headroom, not on these cases; Luna is
the first candidate to switch to after a held-out set and repeat runs (decisions §2,
[evaluation.md](evaluation.md)). `temperature` is sent only when set,
because current reasoning models reject it. The loop speaks the OpenAI Responses API through an
`LLMClient` interface; a second provider would be a second adapter, not built.

The evaluation is deterministic, not LLM-as-judge: the truth is a number the analytics already
compute, so checking it is exact, cheap and repeatable. The cost is that explanation quality is
not scored; it is reviewed by reading answers. A judged rubric would earn its place for
open-ended output (memos, document summaries). Both no-tools runs of GPT-6.2 Sol use the same
neutral analyst prompt (`evals/baseline.py`): 2/24 in [eval-results.md](eval-results.md) and
3/24 in the 2026-12-07 version's model comparison. The main run leaves the baseline's reasoning effort at
the model's default and the comparison sets it to low; with one run each, a one-case difference
is within run-to-run variation.

## F. If RAG were added (not built)

RAG would enter as one more tool, not a replacement for the analytics: airport master plans and
FAA capital-programme documents, chunked with airport, year and document type as metadata;
answers cite passages; the grounding check would have to tell numbers from tools apart from
numbers quoted from documents, and retrieval would get its own evaluation (recall on a labelled
set, citation faithfulness) separate from answer quality. Retrieved text is untrusted input.

## G. Scaling out (not built)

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

## H. Build and run

The `Dockerfile` defines the image: multi-stage, non-root, with the frontend and the snapshot
baked in and secrets passed at run time. The ECS task definition in `deploy/` defines how it
runs: 0.5 vCPU, 1 GB, port 8000, a health check on `/api/health`, secrets from SSM Parameter
Store, and a task role limited to the conversations table. It has not been deployed. The demo
runs the same image on a Lightsail container service because it took about an hour and costs
about USD 7 a month; the cost of that choice is keys as plain environment variables, no WAF and
one small node ([decisions §10](decisions.md#10-hosting), [deploy/README.md](../deploy/README.md)).

## I. Taking it to a client

- **Analyst workflow:** start from how analysts build a shortlist today, and fit the agent into
  that: a shortlist with sources an analyst can check and export, not a chat to trust blindly.
- **Data contracts:** agree each source's schema, refresh schedule and owner; alert when a feed
  is late or changes shape. Add the client's licensed data (schedules, internal deal data) here.
- **Validate the weights with the investment team:** back-test the score against past
  investments and the team's own rankings, then set the default weights and universe together.
- **Success metrics:** time to a first shortlist, share of answers with no unsupported numbers,
  analyst corrections per answer, and how many shortlisted airports reach deeper review.

## J. What I'd do next

1. Route-level T-100 data, to see which markets drive growth and where capacity is missing.
2. Gate and terminal inventory (airport master plans, FAA data) for real capacity, not proxies.
3. OAG or Cirium schedules for forward-looking capacity.
4. Census demand drivers: population and income growth in each airport's catchment.
5. Terminal-level revenue (concessions, parking, rents) and project cost data, so the payback
   no longer rests on whole-airport averages and the investor's own figures.
6. Evals in CI against a recorded model, so regressions show up on every change.
7. Authentication and per-user history for the chat app.
