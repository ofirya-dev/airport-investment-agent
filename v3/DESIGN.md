# Design note

The brief asks where a terminal renovation would be most profitable from added capacity.
The agent answers in a fixed order: **screen, then score, then price**.

## Scoring

1. **Demand score** (`scoring.rs`). Five components, each a *national percentile* among the
   228 US airports with at least 100,000 passengers in the trailing twelve months (T12M):
   growth vs the prior T12M (30%), utilisation = load factor (25%), scale = passengers
   (20%), pricing = fare premium over a national ln(fare) on ln(distance) fit (15%), airfield
   = departures per runway (10%). Score = 100 × Σ weight × percentile. A missing component
   is scored at the median and flagged, with bounds and coverage.
2. **Robustness.** Each weight moves ±10 points (10 variants); the answer reports how often
   the top 3 changes. Airports within 3 points of the leader are a *near tie*: their order is
   not a finding.
3. **Feasibility screen** (`feasibility.rs`, beside the score, never in it). A signal is
   *elevated* at or above the 75th percentile. Each airport gets one status:
   `investigate_terminal_expansion`, `potential_airfield_constraint`, `insufficient_evidence`
   or `weak_demand_signal`. These are screening rules, not calibrated thresholds.
4. **Terminal-fit order**: status group first, then score. Sourced legal caps
   (`binding_constraints.csv`) move airports: a cap on passengers or gates places an airport
   after the airfield group; a cap on flights moves a terminal candidate into that group.
   New England: PWM, BDL, BTV, then BOS; BGR scores highest but has a weak demand signal.
5. **Payback** (`payback.rs`): capex / (added passengers × revenue per enplanement × margin),
   with revenue and margin from the airport's FAA Form 127 filing and a ±20% range. Capex
   and added passengers come from the investor; costs are **never invented**. A filed margin
   under 5%, or a sourced passenger or gate cap, stops the computation and says why. Given a
   target payback instead, the formula runs backwards to the traffic the project needs.

Other questions:
- **Congestion** (`congestion.rs`): mean national percentile of taxi-out, departure delay,
  share delayed 15+ minutes, departures per runway and load factor.
- **Long-haul** (`long_haul.rs`): counted route by route from T-100 segments for all,
  passenger, cargo, domestic and international departures, at 3,000 mi and 2,485 mi. The
  definition changes the answer (Anchorage: 4.9% to 41.1%), so every definition is shown.
- **Unmet demand** (`unmet.rs`): a *headroom deficit*, the seats by which months ran above
  an assumed load-factor target (85%; also 80% and 90%). Fare, taxi-out and delay
  percentiles say *why*. It measures how full flights ran, not travellers turned away.

## Trade-offs

- **Deterministic analytics, LLM at the edge.** Answers are reproducible and testable; the
  cost is that the agent cannot answer outside its seven tools, and says so.
- **A proxy instead of a guess.** Rejected demand and project costs are not in public data,
  so the agent reports a deficit against a stated target and asks for capex. It is less
  satisfying than one number, and it is honest.
- **Percentiles, not absolute thresholds.** Comparable across metrics and robust to units;
  the weights are a judgement, hence the sensitivity run and the near-tie rule.
- **Plain Rust over Parquet rows, no SQL engine.** About 380k rows load in under a second.
  KPI reference values were cross-computed in SQL (DuckDB); float sums may differ in the
  last bits, so those tests allow a relative error of 1e-12. Rounded outputs are identical.
- **Committed snapshot, refresh on demand.** Results do not drift between runs. `airport
  refresh` rebuilds only the two API-sourced tables (Socrata); the file-sourced tables stay
  as committed, with their URLs in `manifest.json`. `refresh --check` reports staleness.
- **Simple name matching** (`geography.rs`): code, then a short alias list, then a substring
  of city or airport name, busiest first. Ambiguity ("Portland") is returned, not hidden;
  "City, State" is not parsed.
- **Caveat and assumption text is kept** although it costs lines: saying what the data
  cannot show is part of the method.

## Where AI is used, and where it is not

- **Deterministic code** computes every number. `airport brief` needs no model.
- **The LLM** (OpenAI Responses API, `agent.rs`) resolves airport names, maps the question
  to typed tools (`tools.rs`, strict JSON schemas) and writes the prose.
- **Grounding** (`grounding.rs`): every number in a draft answer must match a number in the
  session's tool outputs within rounding. k/M/B scaling, percent vs fraction and thousands
  separators are handled; years, ordinals and numbers the user typed are exempt. On a
  failure the model is asked once to revise; if it still fails, the answer is printed with
  a warning listing the unverified numbers.
- **The system prompt** forbids computing new figures, inventing costs and investment advice.

## Known gaps

- Stdin chat only (no web UI, no voice); the chat loop is tested offline, never against the
  live model.
- The payback screen takes no revenue or margin override; several caps on one airport are
  joined into one reason.
