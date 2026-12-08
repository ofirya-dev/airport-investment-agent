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
        TOOLS[9 typed tools]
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

- **Snapshot and analytics.** A batch job writes five public sources to Parquet with a
  provenance manifest, committed so the app, tests and evals run offline on the same numbers.
  The analytics are pure functions over it; `uv run airport-agent brief` needs no key.
- **Tools:** nine wrappers with strict input schemas; results carry period, method and caveats.
- **Agent loop** (`agent/core.py`, 265 lines): send prompt, history and tool schemas, run the
  requested tools, repeat; the last step forbids tools so the model must answer. Every turn is
  traced.
- **Hosting:** the image runs on AWS Lightsail; an ECS Fargate design is in `deploy/`, not
  deployed ([design-details A2](design-details.md#a2-deployed-demo-services-and-data-stores)).

## 2. Scoring methodology

A terminal question is answered in three steps, and only the first gives an order:
1. **Screen** (the answer): a terminal-fit shortlist groups airports by feasibility status
   (candidate for terminal due diligence, potential airfield constraint, insufficient evidence,
   weak demand), with sourced legal caps applied, and sorts each group by the demand score.
2. **Score** (the input): the expansion-opportunity score below measures demand against capacity.
3. **Payback** (on request): `payback_screen`, from the investor's own capex and traffic.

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
airfield weigh least because they are weaker proxies. Beside the score, not in it, each airport
shows its operating revenue per enplanement from its FAA Form 127 filing (FY2025, 221 of 228
universe airports): the historical revenue base, a whole-airport average. No project cost or
terminal revenue is in the data, so neither the score nor this figure estimates return. For
"most profitable", `payback_screen` gives a simple payback from the investor's own capex and
added passengers, with the airport's filed revenue per enplanement and operating margin before
depreciation (overridable): undiscounted, with a ±20% range. Missing inputs are asked for, never
estimated. Where the filed margin is under 5% (207 of 434 FY2025 filings: many airports run near
break-even), it asks for the investor's margin rather than report a payback of centuries. Where
a sourced passenger or gate cap applies (SNA, DAL) it gives no payback and quotes the cap, since
the added passengers may not be allowed.

*Worked example, inputs hypothetical (an investor's, not estimates):* PWM, capex $200 million,
300,000 added enplanements a year. Filed revenue $27.03 per enplanement × 31.1% margin ×
300,000 = $2.52 million a year: a payback of 79.4 years (55.1-124.1). Operating margin alone
rarely funds a terminal; passenger facility charges, bonds and grants do, so this is a
conservative screen, not the financing case.

**Uncertainty and feasibility,** in brief (full rules and New England figures in
[design-details B2](design-details.md#b2-score-details-missing-data-robustness-feasibility)):
- A missing KPI counts as the median and is flagged; the result gives the score with that
  component at 0 and 100 (bounds, not a confidence interval) and is marked provisional under
  80% weighted coverage. Fares cover 144 of the 228 universe airports.
- Each weight moves ±10 points; the result reports order changes and near ties (within 3
  points). New England's BGR, BOS and PWM are a near tie: read them as a shortlist.
- A feasibility screen sits beside the score and does not change it: high demand with an
  elevated airfield (taxi-out, delays, departures per runway) reads as a potential airfield
  constraint, where a terminal alone may not help; high demand without it, as a candidate for
  terminal due diligence. Thresholds are stated and uncalibrated. Sourced legal limits (slots,
  passenger or gate caps) feed the same screen. For a terminal question the answer leads with the
  resulting terminal-fit shortlist; the score order is its demand input, not a second answer.

| Other measure | Definition | Brief answer |
|---|---|---|
| Congestion index | equal-weight mean percentile of taxi-out, departure delay, share 15+ min late, departures per runway, load factor; missing indicators left out | LAX 66.4 vs SNA 53.6, driven by taxi-out time and load factor, then departures per runway; LAX's congestion is on the airfield, SNA's binding limit is regulatory (its settlement caps) |
| Long-haul share | domestic On-Time departures of 3,000+ miles (exact); international T-100 departures if their average distance qualifies | ANC at 3,000 mi: 4.9% of domestic passenger flights, 18.5% of all departures (estimate); at 4,000 km (2,485 mi): 17.8% and 29.6% |
| Unmet demand (proxy: capacity headroom deficit) | Σ over 12 months of max(0, passengers / 0.85 − seats), as equivalent departures at current seats per departure | SFO 850,127 / 67,382 / 0 seats at 80% / 85% / 90% targets (about 396 departures at 85%) |

**Limits of the numbers.** T-100 counts departing passengers (about half the published total).
Load factor, fare premium and runway count are proxies. Rejected demand is not observable: the
headroom deficit says flights ran fuller than an assumed target, not that anyone was turned
away, and it moves a lot with the target (SFO: 67,382 seats at 85%, 850,127 at 80%).

## 3. Key trade-offs

| Choice | Alternative | Why | Cost | What would change it |
|---|---|---|---|---|
| National percentiles, fixed stated weights | Min-max within the question; hub-class peers; fitted weights | Same meaning in every question; no outcome data to fit weights | A small fast grower can outrank a large hub; weights are judgement, not back-tested | Data on past expansions; investors who compare within a hub class |
| Own short loop on the OpenAI Responses API | LangChain (model and tool abstractions); LangGraph (checkpointed state graph); OpenAI Agents SDK | State is a message list; every step is visible in one file | We maintain loop, persistence and tracing; a crash mid-turn loses the turn; one provider (a second is another `LLMClient` adapter) | Flows that must resume after a crash or wait for human approval |
| Nine typed tools, called in-process, also served over MCP (stdio) | Agent running the CLI in a shell; text-to-SQL | Typed arguments, output with caveats, no shell to sandbox | Only what the tools cover; schemas cost tokens per call; MCP is local, no auth | A sandboxed coding agent (a CLI costs no schema tokens); many ad-hoc questions: read-only SQL, labelled exploratory |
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
- **Grounding check:** code finds every number in the answer in the conversation's tool output,
  with signs and percentages checked; numbers only in the user's message are shown as
  unverified. It warns after streaming and cannot block, and it cannot tell that a number
  belongs to the right airport or period ([design-details D](design-details.md#d-grounding-rules-agentgroundingpy)).
- **Scope:** US airport analysis only, no buy or sell advice, declines without figures.
- **Injection:** the defence is the rule that every number comes from a tool; tested by two
  golden cases and one regression case. No classifier.

**How it is measured.** 24 golden cases scored by fixed rules against values computed at run
time, no LLM judge: the agent passes 24/24 on four OpenAI models; the same models without tools
pass 2-4/24, and seven Bedrock models 1-3/24. Ten regression cases check the fixes above,
including wording and which airport a number belongs to. Both sets were tuned while reading
their answers, so they show what the tools add, not general accuracy; a held-out set is next.
Detail: [evaluation.md](evaluation.md).

## 5. Assumptions, uncertainty and scope

- **Scope:** US airports in BTS T-100, which lags about three months; every result states its
  period. Analysis support, not investment advice. Ranking by return would need airport financial
  reports and project cost estimates.
- **Parameters are assumptions,** stated and editable: the weights, the 100,000-passenger
  universe, the 3,000-mile long-haul threshold, the 85% target load factor, the 75th-percentile
  feasibility thresholds and the 80% coverage cut for provisional scores.
- **Uncertainty is reported** as flags, missing-data bounds, order changes, near ties and
  screening statuses, not as confidence intervals.

## 6. Design questions and where they are answered

| Question | Short answer | Detail |
|---|---|---|
| MCP or a CLI as the agents' interface? | Both, over one tool registry: MCP for agents, the CLI for people and scripts; the in-app agent calls the tools in process. | [ADR 0009](decisions/0009-tool-exposure.md) |
| LangChain or LangGraph? | Neither: a 265-line loop is enough for one model, nine tools and short turns. LangGraph once a flow must branch, wait for a human or resume after a crash; LangChain's main gain here, a second provider, is one adapter. | [ADR 0002](decisions/0002-llm-provider-and-orchestration.md), section 3 |
| RAG? | Not for numbers, which come from SQL. RAG would be one more tool over documents (master plans). | [design-details F](design-details.md#f-if-rag-were-added-not-built) |
| Many services and agents on shared models? | Tokens and spend are scarce: an AI gateway with per-team quotas, queues for batch work, deploys gated on evals. | [design-details G](design-details.md#g-scaling-out-not-built) |
| Which AI engineering practices are used? | Strict tool schemas, a grounding check, deterministic evals against a no-tools baseline, per-turn traces, a cacheable prompt, context trimming. | Section 4, [design-details A](design-details.md#a-data-flow-and-runtime) |
| Dockerfile or ECS task definition? | The `Dockerfile` builds the image; the task definition says how it runs (CPU, memory, secrets, IAM role, health check). | [ADR 0010](decisions/0010-hosting.md), [deploy/](../deploy/README.md) |

