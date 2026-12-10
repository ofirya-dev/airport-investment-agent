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
   *elevated* at or above p75. Each airport gets one status, `investigate_terminal_expansion`,
   `potential_airfield_constraint`, `insufficient_evidence` or `weak_demand_signal`, where high
   demand = load factor >= p75, or growth and fare premium both >= p75 (a score can be high on
   one component; the screen needs the pattern). Screening rules, not calibrated thresholds.
4. **Terminal-fit order**: status group first, then score. Sourced legal caps
   (`binding_constraints.csv`) move airports: a cap on passengers or gates places an airport
   after the airfield group; a cap on flights moves a terminal candidate into that group.
   New England: PWM, BDL, BTV, then BOS; BGR scores highest but has a weak demand signal.
5. **Payback** (`payback.rs`): cash per added passenger = Form 127 revenue per enplanement ×
   filed margin (shown beside each score); payback = capex / (added passengers × that cash),
   ±20% low/base/high, plus discounted payback at an assumed 7% real rate. Capex and traffic
   come from the investor (**never invented**); a margin under 5% or a sourced passenger/gate
   cap stops it. Given a target payback, it runs backwards to the traffic the project needs.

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
  so the agent reports a deficit against a stated target and asks for capex.
- **Percentiles, not absolute thresholds.** Comparable across metrics and robust to units;
  the weights are a judgement, hence the sensitivity run and the near-tie rule.
- **Rust, not Python.** The agent loop (`agent.rs`, about 311 lines without tests) is plain HTTP against the
  Responses API, no framework: every model call and tool result is visible, and tests drive it
  with scripted replies. One typed struct per tool result is both the analytics output and the
  JSON the model reads, so schema and numbers cannot drift. A forward-deployed analyst gets one
  executable, web page compiled in, `data/` read beside it (else the build tree). Cost: Python is faster to prototype and has
  ready data tooling. Measured: `brief` 0.4 s, an 8 MB executable, `cargo test` about 3 s.
- **Committed snapshot, refresh on demand.** Reproducible: `airport refresh` rebuilds all eight
  tables from public sources, not author-supplied files; a failed fetch changes nothing.
- **Simple name matching** (`geography.rs`), busiest first; ambiguity ("Portland") is returned.

## Where AI is used, and where it is not

- **Deterministic code** computes every number. `airport brief` needs no model.
- **The LLM** (OpenAI Responses API, `agent.rs`) resolves airport names, maps the question
  to typed tools (`tools.rs`, strict JSON schemas) and writes the prose.
- **Grounding** (`grounding.rs`): every number in a draft answer must match a number in the
  session's tool outputs within rounding. k/M/B scaling, percent vs fraction and thousands
  separators are handled; years and ordinals are exempt. On a failure the model is asked
  once to revise; what still fails, or only repeats the user's own numbers, is a warning.
- **Follow-ups**: the session keeps the thread id and earlier tool outputs, so follow-ups need
  no restating and earlier numbers still pass grounding; a failed turn changes nothing.
- **The system prompt** forbids computing new figures, inventing costs and investment advice.
- **Evaluation** (`eval.rs`): 27 cases in 11 categories, truths from tool calls, never typed; the
  brief's cases add a keyword reasoning rubric; `--runs N` reports pass-rate spread and latency.
  No key: `eval --offline` replays each case through the agent loop with a scripted model.

## Known gaps

- The payback screen takes no revenue or margin override; several caps on one airport are
  joined into one reason.
