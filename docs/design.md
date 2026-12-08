# Design: Airport Investment Intelligence Agent

Date: 2026-12-08. Data: T-100 to 2026-08, On-Time to 2026-09, DOT fares to 2026-Q1. Reads on its
own; [appendix.md](appendix.md) has the formulas, worked answers and grounding rules.

## Summary

A chat agent for analysts at a US airport-modernisation investor. It answers questions such as
"which New England airports are strong candidates for terminal expansion?", handles follow-ups,
and states each answer's period, method, assumptions and caveats. The one design idea: **the LLM
chooses the analysis and explains it; code computes every number**, over a dated snapshot of
public data (BTS, DOT, FAA, OurAirports), and a check flags any number no tool returned.

A congested airport is not necessarily a good terminal investment: runways, slots or a legal cap
may bind, which a bigger terminal does not lift. So a terminal question gets **one ordering**:
the screen group first (feasibility status and sourced legal limits), then the demand score
within each group. The score and its rank are still reported as the input to that order, not
as a second answer. Payback is on request, from the investor's own capex and traffic.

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

**Screen.** High demand means load factor at or above the 75th percentile, or growth and fare
premium both there. With at least two elevated airfield signals (taxi-out, delays, departures per
runway) it reads as a potential airfield constraint, where a terminal alone may not help; without
them, as a candidate for terminal due diligence. The groups, in order: candidate, airfield
constraint, insufficient evidence, weak demand. A sourced passenger or gate cap places an airport
after the airfield group; a flight cap (slots) moves a candidate into it. Thresholds are stated
and uncalibrated.

**Answer order** (`terminal_fit_order`): screen group, then score. New England: PWM, BDL, BTV
(candidates), BOS (airfield), HVN (insufficient evidence), then weak demand. This is how
small-base growth is handled: BGR has the highest score (65.7) on growth at the 95th percentile,
but its load factor (72nd) and fare premium (43rd) are under the threshold, so the screen reads
weak demand and BGR is sixth of ten.

**Uncertainty.** A missing KPI counts as the median and is flagged, with the score at that
component's 0 and 100 (bounds, not a confidence interval); under 80% weighted coverage the score
is provisional. Each weight moves ±10 points and the result reports order changes and near ties
(within 3 points): BGR, BOS and PWM are one ([appendix B2](appendix.md#b2-score-details-missing-data-robustness-feasibility)).

**Payback.** `payback_screen` = capex / (added enplanements × revenue per enplanement ×
operating margin before depreciation), undiscounted, ±20%. Revenue and margin come from the
airport's FAA Form 127 filing (FY2025), a whole-airport average; capex and added passengers come
from the investor, never the agent. Under a 5% filed margin (BGR) it asks for the investor's; under a
sourced passenger or gate cap (SNA, DAL) it gives none. Terminals are funded mostly by passenger
facility charges, bonds and grants, so this is a conservative screen, not the financing case.
*Example, investor's inputs:* $200 million to pay back in 20 years needs 402,492 added passengers
a year at BOS (1.9% of its traffic) but 1,191,009 at PWM (93.0%).

**Unmet demand** (proxy: headroom deficit) = Σ over 12 months of max(0, passengers / target −
seats). The headline uses an 85% target: SFO is short 67,382 seats, about 396 departures, with 1
of 12 months above target. Sensitivity: 850,127 seats at 80%, none at 90%. Rejected demand is not
observable, so this says flights ran fuller than a target, not that anyone was turned away.

**Other measures.** Congestion index: equal-weight mean percentile of taxi-out, departure delay,
share 15+ min late, departures per runway and load factor. Long-haul share: departures on T-100
segments of 3,000+ miles / all departures, by route (passenger and cargo service shown apart).

## 2. Key trade-offs

| Choice (alternatives) | Why | Cost, and what would change it |
|---|---|---|
| National percentiles, fixed stated weights (min-max within the question; hub-class peers; fitted weights) | Same meaning in every question; no outcome data to fit weights | A small fast grower can outrank a large hub; weights are judgement. Data on past expansions, or investors who compare within a hub class |
| Own short loop on the OpenAI Responses API (LangChain; LangGraph; OpenAI Agents SDK) | State is a message list; every step is visible in one file | We maintain loop and tracing; a crash mid-turn loses the turn; one provider. Flows that must resume after a crash or wait for human approval |
| Nine typed tools, called in-process (agent running a CLI in a shell; text-to-SQL) | Typed arguments, output with caveats, no shell to sandbox | Only what the tools cover; schemas cost tokens. Many ad-hoc questions: read-only SQL, labelled exploratory |
| No RAG (embed documents and retrieve) | The questions are about structured statistics | Cannot say whether an expansion is funded. Master plans as a source: one more tool, with citations |
| Headroom deficit at an 85% load-factor target, with 80% and 90% as sensitivity (a spill model giving turned-away passengers as a range) | Uses only observed seats and passengers; the target is stated and varied | Does not estimate rejected demand. A spill model needs demand variability (a k factor) that no public data gives; with booking data it would |
| Committed snapshot of free public data (public APIs per question; OAG or Cirium) | Reproducible, fast, offline tests; free and citable | As old as the last refresh. Daily data: a scheduled job; a client licence for forward capacity |

Six more engineering choices (MCP vs CLI, LangChain vs LangGraph, RAG, many services and agents
on shared models, AI practices, Dockerfile vs ECS): [appendix](appendix.md#engineering-choices-behind-this-build).

## 3. Where AI is used, and where it is not

In one turn the LLM answers or calls tools; code runs them (SQL and Python over the snapshot).
This repeats, with tools disabled at step 8; code then runs the grounding check.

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

**Runtime.** `make refresh` writes a committed Parquet snapshot with a provenance manifest, so
app, tests and evals agree offline (`uv run airport-agent brief` needs no key). DuckDB and Python
compute; the agent loop is `agent/core.py` (265 lines); a React chat streams from FastAPI over
SSE. Threads: SQLite, or DynamoDB on the hosted demo. Live data: FAA NAS Status only.

## 4. Evaluation and limits

24 golden cases scored by fixed rules, no LLM judge: the agent passes 24/24; the same model
without tools, 2/24 ([evaluation.md](evaluation.md)). Known weaknesses:

- **The score alone rewards small-base growth** (BGR, 477,626 passengers); the screen group
  comes first in the answer, so BGR is sixth, but a score-only question still lists it first.
- **Sourced gate counts (10 airports) are throughput, not capacity,** and are never scored; gate
  capacity and use are not in public data.
- **The golden set was tuned on its answers,** so 24/24 shows what the tools add, not general
  accuracy. The agent-vs-no-tools report is the 2026-12-07 run, one run per side; an agent-only
  rerun on the current features (2026-12-08) also passes 24/24, and a regression case now covers
  `payback_screen` and passed on its first run (2026-12-08, [evaluation.md](evaluation.md)).
- **Equivalent departures count cargo departures too,** moving SFO's figure by about 1%.
- **Not analysed:** delay and cancellation patterns, a demand forecast, project costs.

## 5. Assumptions

US airports in BTS T-100 (about three months' lag; every result states its period). Analysis
support, not investment advice. Every parameter is a stated, editable assumption: weights, the
100,000-passenger universe, the long-haul threshold, the target load factor, the screen thresholds and the
coverage cut. Uncertainty is reported as flags, bounds and near ties, not confidence intervals.
