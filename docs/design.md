# Design: Airport Investment Intelligence Agent

Date: 2026-12-08. Data: T-100 to 2026-08, On-Time to 2026-09, DOT fares to 2026-Q1. Two
appendices: [design-details.md](design-details.md) (formulas, worked answers, runtime) and
[decisions.md](decisions.md) (every alternative considered).

## Summary

A chat agent for analysts at a firm that invests in US airport modernisation. It answers
questions such as "which New England airports are strong candidates for terminal expansion?",
handles follow-ups, and states each answer's data period, method, assumptions and caveats. The
one design idea: **the LLM chooses the analysis and explains it; code computes every number**,
over a dated snapshot of public data (BTS, DOT, FAA, OurAirports), and a check flags any number
in an answer that no tool returned. A congested airport is not necessarily a good terminal
investment: the limit that binds may be runways, slots or a legal cap, which a bigger terminal
does not lift. So a terminal question is answered in three steps, and only the first gives an
order:

1. **Screen** (the answer): a terminal-fit shortlist groups airports by feasibility status
   (candidate for terminal due diligence, potential airfield constraint, insufficient evidence,
   weak demand), with sourced legal caps applied, and sorts each group by the demand score.
2. **Score** (the input): the expansion-opportunity score measures demand against capacity.
3. **Payback** (on request): `payback_screen`, from the investor's own capex and traffic.

## 1. Scoring methodology

KPIs use the trailing twelve months (T12M), so seasonality cancels out. Each becomes a **national
percentile** among US airports with at least 100,000 T12M passengers (228 of 1,052), ties
counting half. **Score (0-100)** = 100 × Σ weight × percentile; results list each component's
value, percentile and points, and a question can change the weights.

| Component | Weight | KPI (T12M) | What it signals |
|---|---|---|---|
| growth | 30% | passengers / prior T12M passengers − 1 | rising demand |
| utilisation | 25% | passengers / seats (load factor) | demand pressing on what is flown |
| scale | 20% | passengers | size of the opportunity, not need |
| pricing | 15% | fare premium over a national fare-for-distance curve | constrained supply |
| airfield | 10% | departures per open hard-surface runway | how hard the airfield is used |

Growth and utilisation lead because they measure demand against capacity directly; pricing and
airfield weigh least because they are weaker proxies.

**Screen.** High demand (load factor, or growth with a fare premium, at or above the 75th
percentile) with an elevated airfield (taxi-out, delays, departures per runway) reads as a
potential airfield constraint, where a terminal alone may not help; without it, as a candidate
for terminal due diligence. A sourced passenger or gate cap places an airport after every
candidate and airfield constraint whatever its score; a flight cap (slots) moves a candidate into
the airfield group. Thresholds are stated and uncalibrated. Sourced terminal gate counts (10
airports) appear beside the result as passengers per gate: throughput evidence, never scored.

**Uncertainty.** A missing KPI counts as the median and is flagged, with the score at that
component's 0 and 100 (bounds, not a confidence interval); under 80% weighted coverage the score
is provisional. Each weight moves ±10 points and the result reports order changes and near ties
(within 3 points): New England's BGR, BOS and PWM are one
([design-details B2](design-details.md#b2-score-details-missing-data-robustness-feasibility)).

**Payback.** Each airport shows its operating revenue per enplanement from its FAA Form 127
filing (FY2025), a whole-airport average. `payback_screen` = capex / (added enplanements ×
revenue per enplanement × operating margin before depreciation), undiscounted, ±20%. Capex and
added passengers come from the investor, never the agent; under a 5% filed margin it asks for
the investor's, and under a sourced passenger or gate cap (SNA, DAL) it gives none.
*Hypothetical inputs:* PWM, $200 million, 300,000 added enplanements a year: $27.03 × 31.1% ×
300,000 = $2.52 million a year, 79.4 years (55.1-124.1). That length is the point: terminals are
funded mostly by passenger facility charges, bonds and grants, not by operating margin, so this is
a conservative screen, not the financing case.

| Other measure | Definition | Brief answer |
|---|---|---|
| Congestion index | equal-weight mean percentile of taxi-out, departure delay, share 15+ min late, departures per runway, load factor | LAX 66.4 vs SNA 53.6; LAX's congestion is on the airfield, SNA's binding limit is regulatory (its settlement caps) |
| Long-haul share | departures on T-100 segments of 3,000+ miles / all departures, counted by route (all carriers; passenger and cargo service shown apart); a labelled estimate if route data is missing | ANC at 3,000 mi: 29.2% of all departures, 2.7% of passenger-service departures; at 4,000 km: 41.1% and 9.5% |
| Unmet demand (proxy: headroom deficit) | Σ over 12 months of max(0, passengers / target − seats) | SFO 850,127 / 67,382 / 0 seats at 80 / 85 / 90% targets |

T-100 counts departing passengers (about half the published total). Rejected demand is not
observable: the deficit says flights ran fuller than an assumed target, not that anyone was
turned away.

## 2. Key trade-offs

| Choice | Alternative | Why | Cost | What would change it |
|---|---|---|---|---|
| National percentiles, fixed stated weights | Min-max within the question; hub-class peers; fitted weights | Same meaning in every question; no outcome data to fit weights | A small fast grower can outrank a large hub; weights are judgement | Data on past expansions; investors who compare within a hub class |
| Own short loop on the OpenAI Responses API | LangChain; LangGraph; OpenAI Agents SDK | State is a message list; every step is visible in one file | We maintain loop and tracing; a crash mid-turn loses the turn; one provider | Flows that must resume after a crash or wait for human approval |
| Nine typed tools, called in-process | Agent running a CLI in a shell; text-to-SQL | Typed arguments, output with caveats, no shell to sandbox | Only what the tools cover; schemas cost tokens | Many ad-hoc questions: read-only SQL, labelled exploratory |
| No RAG | Embed documents and retrieve | The questions are about structured statistics | Cannot say whether an expansion is funded | Master plans as a source: one more tool, with citations |
| Committed snapshot of free public data | Public APIs per question; OAG or Cirium | Reproducible, fast, offline tests; free and citable | As old as the last refresh | Daily data: a scheduled job; a client licence for forward capacity |

## 3. Where AI is used, and where it is not

The model picks the next tool from the question, the prompt's rules and the tool descriptions;
everything after a tool call is code. One turn:

```mermaid
flowchart TD
    Q[Question + thread history] --> M{"LLM: answer now,<br/>or call tools?"}
    M -->|tool calls| V["Code: validate arguments<br/>(strict schemas)"]
    V --> R["Code: run the analysis<br/>(SQL + Python over the snapshot)"]
    R --> M
    M -->|answer| G["Code: grounding check<br/>(every number must be in tool output)"]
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
| Picks one airport for a loose name ("LA") and says which | Name and region resolution |
| Writes the explanation with caveats from tool output | Exclusions, flags, robustness and near-tie rules |
| Declines out-of-scope questions | The grounding check and the eval scoring |

**Guardrails.** The grounding check finds every number in the answer in the conversation's tool
output, with signs and percentages checked; numbers only the user typed are shown as unverified.
It warns and cannot block, and cannot tell that a number belongs to the right airport
([design-details D](design-details.md#d-grounding-rules-agentgroundingpy)). The agent declines
non-US, non-airport and buy-or-sell questions without figures. Injection is resisted by the same
rule that every number comes from a tool (three test cases, no classifier).

**How it is measured.** 24 golden cases scored by fixed rules, no LLM judge: the agent passes
24/24; the same model without tools, 2/24. The set was tuned while reading answers, so it shows
what the tools add, not general accuracy ([evaluation.md](evaluation.md)).

## 4. Architecture

```mermaid
flowchart LR
    WEB[Web chat<br/>React] --> API[FastAPI<br/>access codes, rate limits, SSE]
    API --> LOOP[Agent loop<br/>grounding check, trace] --> TOOLS[9 typed tools]
    TOOLS --> AN[Analytics<br/>DuckDB + Python] --> SNAP[("Parquet snapshot<br/>+ manifest")]
    CLI[CLI] --> AN
    REF[make refresh<br/>BTS, DOT, FAA, OurAirports] --> SNAP
    LOOP --> LLM[OpenAI Responses API]
    TOOLS --> FAA[FAA NAS Status, live]
    API --> DB[("Threads<br/>SQLite or DynamoDB")]
```

A batch job writes the public sources to Parquet with a provenance manifest, committed so the
app, tests and evals give the same numbers offline (`uv run airport-agent brief` needs no key).
The agent loop (`agent/core.py`, 265 lines) sends prompt, history and tool schemas, runs the
requested tools and repeats; the last step forbids tools so the model must answer. The image
runs on AWS Lightsail ([design-details A2](design-details.md#a2-deployed-demo-services-and-data-stores)).

## 5. Assumptions

US airports in BTS T-100 (about three months' lag; every result states its period). Analysis
support, not investment advice. Every parameter is a stated, editable assumption: weights, the
100,000-passenger universe, the long-haul threshold, the target load factor, the screen
thresholds and the coverage cut. Uncertainty is reported as flags, bounds, order changes, near
ties and screen statuses, not as confidence intervals.

## 6. Design questions

| Question | Short answer | Detail |
|---|---|---|
| MCP or a CLI as the agents' interface? | One typed tool registry: the agent calls it in process, the CLI serves people. For other agents, MCP over the same registry rather than a shell; a stdio MCP server was built and left out of this version, since the brief asks for chat. | [decisions §9](decisions.md#9-tool-exposure) |
| LangChain or LangGraph? | Neither: a 265-line loop is enough for one model, nine tools and short turns. LangGraph once a flow must branch, wait for a human or resume after a crash. | [decisions §2](decisions.md#2-llm-provider-and-orchestration) |
| RAG? | Not for numbers, which come from SQL; one more tool over master plans. | [design-details F](design-details.md#f-if-rag-were-added-not-built) |
| Many services and agents on shared models? | An AI gateway with per-team quotas, queues for batch work, deploys gated on evals. | [design-details G](design-details.md#g-scaling-out-not-built) |
| Which AI engineering practices? | Strict tool schemas, a grounding check, deterministic evals against a no-tools baseline, per-turn traces, a cacheable prompt, context trimming. | Section 3 |
| Dockerfile or ECS task definition? | The Dockerfile builds the image; the task definition says how it runs (CPU, memory, secrets, IAM role, health check). | [decisions §10](decisions.md#10-hosting), [deploy/](../deploy/README.md) |
