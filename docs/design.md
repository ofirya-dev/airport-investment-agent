# Design: Airport Investment Intelligence Agent

Date: 2026-12-08. Data: T-100 to 2026-08, On-Time to 2026-09, DOT fares to 2026-Q1. Reads on its
own; [appendix.md](appendix.md) has the formulas, worked answers, grounding rules, runtime and
every alternative considered.

## Summary

A chat agent for analysts at a US airport-modernisation investor. It answers questions such as
"which New England airports are strong candidates for terminal expansion?", handles follow-ups,
and states each answer's period, method, assumptions and caveats. The one design idea: **the LLM
chooses the analysis and explains it; code computes every number**, over a dated snapshot of
public data (BTS, DOT, FAA, OurAirports), and a check flags any number no tool returned. A
congested airport is not necessarily a good terminal investment: runways, slots or a legal cap
may bind, which a bigger terminal does not lift. So a terminal question has three steps:

1. **Screen** (the answer): a terminal-fit shortlist groups airports by feasibility status
   (candidate for terminal due diligence, potential airfield constraint, insufficient evidence,
   weak demand), with sourced legal caps applied, and sorts each group by the demand score.
2. **Score** (the input): the expansion-opportunity score measures demand against capacity.
3. **Payback** (on request): `payback_screen`, from the investor's own capex and traffic.

## 1. Scoring methodology

KPIs use the trailing twelve months (T12M), so seasonality cancels out. Each becomes a **national
percentile** among US airports with at least 100,000 T12M passengers (228 of 1,052), ties
counting half. **Score (0-100)** = 100 × Σ weight × percentile; results list each component's
value, percentile and points, and a question can change the weights. Growth and utilisation lead
because they measure demand against capacity directly; pricing and airfield are weaker proxies.

| Component | Weight | KPI (T12M) | What it signals |
|---|---|---|---|
| growth | 30% | passengers / prior T12M passengers − 1 | rising demand |
| utilisation | 25% | passengers / seats (load factor) | demand pressing on what is flown |
| scale | 20% | passengers | size of the opportunity, not need |
| pricing | 15% | fare premium over a national fare-for-distance curve | constrained supply |
| airfield | 10% | departures per open hard-surface runway | how hard the airfield is used |

**Screen.** High demand (load factor, or growth with a fare premium, at or above the 75th
percentile) with an elevated airfield (taxi-out, delays, departures per runway) reads as a
potential airfield constraint, where a terminal alone may not help; without it, as a candidate
for terminal due diligence. A sourced passenger or gate cap places an airport after every
candidate and airfield constraint; a flight cap (slots) moves a candidate into the airfield
group. Thresholds are stated and uncalibrated. Sourced gate counts (10 airports) appear beside
the result as passengers per gate: throughput evidence, never scored.

**Uncertainty.** A missing KPI counts as the median and is flagged, with the score at that
component's 0 and 100 (bounds, not a confidence interval); under 80% weighted coverage the score
is provisional. Each weight moves ±10 points and the result reports order changes and near ties
(within 3 points): New England's BGR, BOS and PWM are one ([appendix B2](appendix.md#b2-score-details-missing-data-robustness-feasibility)).

**Payback.** Each airport shows its operating revenue per enplanement from its FAA Form 127
filing (FY2025), a whole-airport average. `payback_screen` = capex / (added enplanements ×
revenue per enplanement × operating margin before depreciation), undiscounted, ±20%. Capex and
added passengers come from the investor, never the agent; under a 5% filed margin it asks for
the investor's, and under a sourced passenger or gate cap (SNA, DAL) it gives none. Terminals are
funded mostly by passenger facility charges, bonds and grants, not by operating margin, so this is
a conservative screen, not the financing case.
*Example, investor's inputs:* $200 million to pay back in 20 years needs 402,492 added passengers a
year at BOS (1.9% of its traffic) but 1,191,009 at PWM (93.0%); SNA's cap and BGR's thin filed
margin give no figure.

**Other measures.** Congestion index: equal-weight mean percentile of taxi-out, departure delay,
share 15+ min late, departures per runway and load factor. Long-haul share: departures on T-100
segments of 3,000+ miles / all departures, by route (passenger and cargo service shown apart).
Unmet demand (proxy: headroom deficit): Σ over 12 months of max(0, passengers / target − seats);
rejected demand is not observable, so it says flights ran fuller than a target, not that anyone
was turned away.

## 2. Key trade-offs

| Choice (alternatives) | Why | Cost, and what would change it |
|---|---|---|
| National percentiles, fixed stated weights (min-max within the question; hub-class peers; fitted weights) | Same meaning in every question; no outcome data to fit weights | A small fast grower can outrank a large hub; weights are judgement. Data on past expansions, or investors who compare within a hub class |
| Own short loop on the OpenAI Responses API (LangChain; LangGraph; OpenAI Agents SDK) | State is a message list; every step is visible in one file | We maintain loop and tracing; a crash mid-turn loses the turn; one provider. Flows that must resume after a crash or wait for human approval |
| Nine typed tools, called in-process (agent running a CLI in a shell; text-to-SQL) | Typed arguments, output with caveats, no shell to sandbox | Only what the tools cover; schemas cost tokens. Many ad-hoc questions: read-only SQL, labelled exploratory |
| No RAG (embed documents and retrieve) | The questions are about structured statistics | Cannot say whether an expansion is funded. Master plans as a source: one more tool, with citations |
| Headroom deficit at three load-factor targets for unmet demand (a spill model giving turned-away passengers as a range) | Uses only observed seats and passengers; the target is stated and varied | Does not estimate rejected demand. A spill model needs demand variability (a k factor) that no public data gives; with booking data it would |
| Committed snapshot of free public data (public APIs per question; OAG or Cirium) | Reproducible, fast, offline tests; free and citable | As old as the last refresh. Daily data: a scheduled job; a client licence for forward capacity |

Six more design questions (MCP vs CLI, LangChain vs LangGraph, RAG, many services and agents on
shared models, AI practices, Dockerfile vs ECS): [appendix](appendix.md#design-questions).

## 3. Where AI is used, and where it is not

The model picks the next tool from the question, the prompt's rules and the tool descriptions;
everything after a tool call is code. In one turn the LLM answers or calls tools; code validates
the arguments (strict schemas) and runs the analysis (SQL and Python over the snapshot), and this
repeats, with tools disabled at step 8; code then runs the grounding check and streams the answer.

| The LLM does | Code does |
|---|---|
| Interprets the question and follow-ups ("and Portland?") | Every number, percentile, score, share and estimate |
| Picks tools and arguments (airports, weights, thresholds) | Validates arguments against strict schemas |
| Picks one airport for a loose name ("LA") and says which | Name and region resolution |
| Writes the explanation with caveats from tool output | Exclusions, flags, robustness and near-tie rules |
| Declines out-of-scope questions | The grounding check and the eval scoring |

**Guardrails.** The grounding check finds every number of the answer in the session's tool output
(signs and percentages checked; user-typed numbers shown as unverified). It warns, cannot block,
and cannot tell that a number belongs to the right airport ([appendix D](appendix.md#d-grounding-rules-agentgroundingpy)). The agent declines
non-US, non-airport and buy-or-sell questions; injection is resisted by the same tool-only rule.

**Runtime.** `make refresh` writes BTS, DOT, FAA and OurAirports data to a committed Parquet
snapshot with a provenance manifest, so app, tests and evals agree offline (`uv run airport-agent
brief` needs no key). DuckDB and Python compute; nine typed tools feed the agent loop
(`agent/core.py`, 265 lines) on the OpenAI Responses API; a React chat streams from FastAPI over
SSE. Threads: SQLite, or DynamoDB on the hosted demo (AWS Lightsail). Live: FAA NAS Status only.

## 4. Evaluation and limits

24 golden cases scored by fixed rules, no LLM judge: the agent passes 24/24; the same model
without tools, 2/24 ([evaluation.md](evaluation.md)). Known weaknesses:

- **The score rewards small-base growth:** BGR ranks first on growth from 477,626 passengers with
  load factor under the demand threshold, so the answer is the terminal-fit order (two orders).
- **Gate counts are throughput, not capacity;** gate capacity and use are not in public data.
- **The golden set was tuned on its answers,** so 24/24 shows what the tools add, not general
  accuracy; the published report is the 2026-12-07 run, one run per side.
- **Equivalent departures divide by all departures, cargo included,** which moves SFO's figure
  by about 1%; documented, not corrected.
- **Not analysed:** delay and cancellation patterns, a demand forecast, project costs.

## 5. Assumptions

US airports in BTS T-100 (about three months' lag; every result states its period). Analysis
support, not investment advice. Every parameter is a stated, editable assumption: weights, the
100,000-passenger universe, the long-haul threshold, the target load factor, the screen thresholds
and the coverage cut. Uncertainty is reported as flags, bounds, order changes, near ties and screen
statuses, not as confidence intervals.
