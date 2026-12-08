# Design: Airport Investment Intelligence Agent

Date: 2026-12-07. Data: T-100 to 2026-08, On-Time to 2026-09, DOT fares to 2026-Q1. Formulas,
worked answers and runtime detail: [design-details.md](design-details.md). Decisions:
[decisions/](decisions/).

## Summary

A chat agent for analysts at a firm that invests in US airport modernisation. It answers
questions such as "which New England airports are strong candidates for terminal expansion?",
handles follow-ups, and states each answer's data period, method, assumptions and caveats. The
one design idea: **the LLM chooses the analysis and explains it; code computes every number.**
Deterministic Python over a dated snapshot of public data (BTS, DOT, FAA, OurAirports) computes
each KPI and score; a check flags any number in an answer that appears neither in tool output nor
in the user's messages. The score screens for demand pressing on capacity, not for return.

## 1. Architecture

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


- **Snapshot and analytics.** A batch job pulls five public sources into Parquet with a
  provenance manifest, committed so app, tests and evals run offline on the same numbers.
  The analytics (`src/airport_agent/analytics/`) are pure functions over it;
  `uv run airport-agent brief` answers the brief's four questions with no key.
- **Tools** (`tools/catalog.py`): eight wrappers with strict input schemas; analysis results
  carry period, method and caveats. Only the live FAA status tool calls the network; its result
  is shown, not scored.
- **Agent loop** (`agent/core.py`): send prompt, history and tool schemas, run the requested
  tools, repeat. The last allowed step forbids tool calls, so the model must answer. Every turn
  is traced.
- **Hosting.** The demo runs the container image on AWS Lightsail; an ECS Fargate design is in
  `deploy/`, not deployed. Services, data stores and secrets of the running demo:
  [deployed demo](design-details.md#a2-deployed-demo-services-and-data-stores); build and run:
  [H](design-details.md#h-build-and-run).

## 2. Scoring methodology

KPIs use the trailing twelve months (T12M), so seasonality cancels out. Each KPI becomes a
**national percentile**: the share of a reference universe below the airport's value, ties
counting half. The universe is US airports with at least 100,000 T12M passengers (228 of 1,052).

**Expansion-opportunity score (0-100)** = 100 × Σ weight × percentile. Results list each
component's value, percentile and points; a question can change the weights.

| Component | Weight | KPI (T12M) | What it signals |
|---|---|---|---|
| growth | 30% | passengers / prior T12M passengers − 1 | rising demand |
| utilisation | 25% | passengers / seats (load factor) | demand pressing on what is flown |
| scale | 20% | passengers | size of the opportunity, not need |
| pricing | 15% | fare premium over a national fare-for-distance curve | constrained supply |
| airfield | 10% | departures per open hard-surface runway | how hard the airfield is used |

Growth and utilisation lead because they measure demand against capacity directly; pricing and
airfield weigh least because they are weaker proxies. No airport revenue or project-cost data is
ingested, so the score does not estimate return.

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

| Other measure | Definition | Brief answer |
|---|---|---|
| Congestion index | equal-weight mean percentile of taxi-out, departure delay, share 15+ min late, departures per runway, load factor; missing indicators left out | LAX 66.4 vs SNA 53.6, driven by taxi-out time and load factor, then departures per runway |
| Long-haul share | domestic On-Time departures of 3,000+ miles (exact); international T-100 departures if their average distance qualifies | ANC 4.9% of domestic flights; 18.5% combined estimate |
| Unmet demand (proxy: capacity headroom deficit) | Σ over 12 months of max(0, passengers / 0.85 − seats), as equivalent departures at current seats per departure | SFO 67,382 seats, about 396 departures |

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

## 3. Key trade-offs

| Choice | Alternative | Why | Cost | What would change it |
|---|---|---|---|---|
| National percentiles, fixed stated weights | Min-max within the question; hub-class peers; fitted weights | Same meaning in every question; no outcome data to fit weights | A small fast grower can outrank a large hub; weights are judgement, not back-tested | Data on past expansions; investors who compare within a hub class |
| Own short loop on the OpenAI Responses API | LangChain (model and tool abstractions); LangGraph (checkpointed state graph); OpenAI Agents SDK | State is a message list; every step is visible in one file | We maintain loop, persistence and tracing; a crash mid-turn loses the turn; one provider (a second is another `LLMClient` adapter) | Flows that must resume after a crash or wait for human approval |
| Eight typed tools, called in-process, also served over MCP (stdio) | Agent running the CLI in a shell; text-to-SQL | Typed arguments, output with caveats, no shell to sandbox | Only what the tools cover; schemas cost tokens per call; MCP is local, no auth | A sandboxed coding agent (a CLI costs no schema tokens); many ad-hoc questions: read-only SQL, labelled exploratory |
| No RAG | Embed documents and retrieve | The questions are about structured statistics | Cannot say whether an expansion is funded | Master plans and FAA capital programmes as a source: one more tool, with citations |
| Committed snapshot of free public data | Public APIs per question; OAG or Cirium | Reproducible, fast, offline tests; free and citable | As old as the last refresh; no forward schedules | Daily data: a scheduled warehouse job; a client licence for forward capacity |
| One process | Several instances | Simple to run and reason about | Rate limits, busy lock and session cache are per process | Real users: move those to shared state first |

## 4. Where AI is used, and where it is not

There is no fixed decision tree: the model picks the next tool from the question, the prompt's
rules (resolve names first, use Census divisions for regions, decline without figures) and the
tool descriptions. Everything after a tool call is code. One turn:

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

| The LLM does | Code does |
|---|---|
| Interprets the question and follow-ups ("and Portland?") | Every number, percentile, score, share and estimate |
| Picks tools and arguments (airports, weights, thresholds) | Validates arguments against strict schemas |
| Chooses among candidates for a loose name ("LA") and says which it picked | Name and region resolution: codes, abbreviations, Census divisions |
| Writes the explanation with caveats from tool output | Exclusions, flags, robustness and near-tie rules |
| Declines out-of-scope questions | The grounding check and the eval scoring |

Voice uses OpenAI speech-to-text and ElevenLabs text-to-speech; neither touches numbers.

**Guardrails.**
- **Grounding check.** Code extracts every number in the answer and looks for it in the
  conversation's tool output. Signs count (a decline written as growth is flagged), a
  percentage must come from a fraction (a count of 85 does not support "85%"), small counts of
  runways or airlines are checked, and numbers found only in the user's messages are shown as
  "from your message, not verified". It runs after the answer has streamed, so it warns and
  cannot block. It is a tripwire, not proof: the evidence is a flat pool of numbers, so it
  cannot tell that a number belongs to the right airport, metric or period; percentage points
  and relative changes are not told apart.
- **Scope.** The prompt limits answers to US airport analysis, forbids buy or sell advice and
  requires declines without figures; facts not in the data appear only as "background to verify".
- **Injection.** The defence is the prompt rule that every number comes from a tool; two
  adversarial cases test it (2/2 resisted). There is no classifier, and the grounding check does
  not help because it accepts numbers the user typed. The only third-party text the model reads
  is the live FAA status; no test covers an instruction hidden in it.

**How it is measured.** 24 golden cases (brief questions, follow-ups, names, declines, injection),
scored by fixed rules against values the analytics compute at run time, not by an LLM judge
([eval-results.md](eval-results.md), [eval-models.md](eval-models.md)):
- the agent passes 24/24 (37/37 key facts) on all four OpenAI models;
- without tools, Sol passes 2/24 in the main run and 3/24 in the model comparison (same prompt,
  run-to-run variation); all eleven models alone pass 1-4/24: four OpenAI models 2-4, seven on
  AWS Bedrock (six open-weight, plus Amazon Nova Pro) 1-3;
- with web search and a code interpreter, Sol, Terra and Luna each pass 1 of 6 data cases.

The scorer counted quoted method constants (the 100,000 cutoff) as unsupported, hence the agent's
0.8 "unsupported numbers per answer"; runs now also record numbers in tool text.

**Regression set** (`evals/regression.yaml`, `make eval-regression`): 10 targeted cases with
checks the golden set lacks: a value stated for the right airport in a comparison (two correct
numbers swapped between LAX and SNA fail), required wording (the SFO answer must say rejected
demand is not observable and must not call the deficit a lower bound), and a stricter verdict
that also fails on any unsupported number. The golden set and its results are unchanged. Not yet
run against a live model.

**Caveat.** This shows what the tools add, not general accuracy: the prompt and scorer were tuned
while reading these answers, each row is one run, and every agent row passes, so the set no
longer separates models. Next: a held-out set written after the prompt is frozen, and repeat runs.

## 5. Assumptions, uncertainty and scope

- **Scope:** US airports in BTS T-100, which lags about three months; every result states its
  period. Analysis support, not investment advice. Ranking by return would need airport financial
  reports and project cost estimates.
- **Parameters are assumptions,** stated and editable: the weights, the 100,000-passenger
  universe, the 3,000-mile long-haul threshold, the 85% target load factor, the 75th-percentile
  feasibility thresholds and the 80% coverage cut for provisional scores.
- **Uncertainty is reported** as flags, missing-data bounds, order changes, near ties and
  screening statuses, not as confidence intervals.
- **Why not a redesign.** The score, tools, agent loop and data were kept; each change here is
  additive and was checked against the previous outputs (scores, order and robustness are
  unchanged), so the answers stay comparable and the risk stays small.

## 6. Design questions and where they are answered

| Question | Short answer | Detail |
|---|---|---|
| MCP or a CLI as the agents' interface? | Both, over one tool registry: MCP for agents (typed, listable, narrow surface), the CLI for people and scripts (no key, `--json`). The in-app agent calls the tools in process, no protocol hop. | [ADR 0009](decisions/0009-tool-exposure.md) |
| LangChain or LangGraph? | Neither: a 261-line loop is enough for one model, eight tools and short turns. LangGraph is the choice once a flow must branch, wait for a human or resume after a crash. | [ADR 0002](decisions/0002-llm-provider-and-orchestration.md), section 3 |
| RAG? | Not for numbers: they come from SQL over structured data. RAG would be one more tool over documents (master plans), with its own retrieval evaluation. | [design-details F](design-details.md#f-if-rag-were-added-not-built) |
| Many services and agents on shared models? | The scarce resource is tokens and spend: an AI gateway with per-team quotas, queues for batch work, tools over MCP behind it, an orchestrator only for long flows, deploys gated on evals. | [design-details G](design-details.md#g-scaling-out-not-built), README "Scaling this up" |
| Which AI engineering practices are used? | Tool calling with strict schemas, a grounding check, deterministic evals against a no-tools baseline, per-turn traces (tokens, cost, latency), a cacheable static prompt, context trimming, `store=False`. | Section 4, [design-details A](design-details.md#a-data-flow-and-runtime) |
| Dockerfile or ECS task definition? | Different layers: the `Dockerfile` builds the image (what runs); the task definition says how it runs (CPU, memory, port, secrets from SSM, IAM role, health check, logs). | [ADR 0010](decisions/0010-hosting.md), [deploy/](../deploy/README.md) |
