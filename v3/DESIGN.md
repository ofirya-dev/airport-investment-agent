# v3 design note

## Question → answer

The brief asks where a terminal renovation would be most profitable from added capacity.
v3 answers in a fixed order: **screen, then score, then price**.

1. **Demand score** (`scoring.rs`). Each airport gets five components, each a *national
   percentile* among the 228 US airports with at least 100,000 passengers in the trailing
   twelve months (T12M):
   - growth (passengers vs the prior T12M), weight 30%
   - utilisation (load factor), weight 25%
   - scale (passengers), weight 20%
   - pricing (fare premium over a national ln(fare) on ln(distance) fit), weight 15%
   - airfield (departures per runway), weight 10%

   Score = 100 × Σ weight × percentile. A missing component is scored at the median and
   flagged, with bounds and coverage reported.
2. **Robustness**. Each weight moves ±10 points (10 variants), and v3 reports how often the
   top 3 changes. Airports within 3 points of the leader are a *near tie*: their order is
   not a finding.
3. **Feasibility screen** (`feasibility.rs`, beside the score, not in it). A signal is
   *elevated* at or above the 75th percentile. Each airport gets one status:
   `investigate_terminal_expansion`, `potential_airfield_constraint`, `insufficient_evidence`
   or `weak_demand_signal`. The rules are screening rules and are not calibrated.
4. **Terminal-fit order**: status group first, then score. Sourced legal caps
   (`binding_constraints.csv`) move airports:
   - a cap on passengers or gates places the airport after the airfield group
   - a cap on flights (slots, hourly limits) moves a terminal candidate into the airfield group

   For New England this gives PWM, BDL, BTV, BOS, … BGR has the highest demand score but
   a weak demand signal.
5. **Payback** (`payback.rs`). Revenue per enplanement and operating margin come from the
   airport's FAA Form 127 filing. The investor supplies capex and the added passengers;
   costs are **never invented**.
   - Payback is shown with a ±20% range.
   - A filed margin under 5%, or a binding passenger or gate cap, stops the computation
     and says why.
   - The inverse gives the added traffic a target payback needs.

## Other questions

- **Congestion** (`congestion.rs`): the mean national percentile of five indicators:
  taxi-out, departure delay, share delayed 15+ minutes, departures per runway and load factor.
- **Long-haul** (`long_haul.rs`): counted route by route from T-100 segments, for all
  departures, passenger and cargo service, and domestic and international flights, at
  3,000 mi and 2,485 mi. The On-Time domestic share is shown beside it. The definition
  changes the answer (ANC: 4.9% to 41.1%), so v3 shows every definition.
- **Unmet demand** (`unmet.rs`): a *headroom deficit*, the seats by which months ran above
  an assumed load-factor target of 85%, shown at 80, 85 and 90%. Fares, taxi-out and
  delay percentiles explain *why*. It measures how full flights ran, not travellers turned
  away; the answer says so.

## Where AI is used, and where it is not

- **Deterministic code** computes every number. The `brief` command needs no model.
- **The LLM** (OpenAI Responses API, `agent.rs`) only maps a question to typed tools
  (`tools.rs`, strict JSON schemas) and writes the prose.
- **Grounding** (`grounding.rs`, ported from v2 with the same rules): every number in a
  draft answer must match a number in the session's tool outputs, within rounding tolerance.
  Scaling such as k/M/B, percent vs fraction, and thousands separators are handled. Years,
  ordinals and numbers the user typed are exempt.
  - If a number fails, the model is asked once to revise.
  - If it still fails, the answer is printed with a warning that lists the unverified numbers.

## Trade-offs

- **Ported exactly, not redesigned.** `tests/frozen.rs` pins every v2 frozen figure, so v3
  is checked against v2 figure by figure.
- **Plain Rust over Parquet rows, no SQL engine.** The data is small (about 380k rows) and
  loads in under a second. Sums of floats can differ from DuckDB in the last bits, so the
  KPI tests allow a relative error of 1e-12; every rounded output is identical.
- **Cut from v2**: DynamoDB sessions, the HTTP API, web UI, voice, deploy files, the eval
  harness, data refresh and airport-name resolution. The model is asked to use IATA codes.
- **Kept, although it costs lines**: v2's caveat and assumption text. The answers say what
  the data cannot show, and that text is part of the method.
- **Known gaps**:
  - The payback screen does not take v2's revenue or margin overrides.
  - Several caps on one airport are joined into one reason; the chat loop is tested offline only.
