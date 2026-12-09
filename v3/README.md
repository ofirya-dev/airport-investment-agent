# Airport terminal-investment agent (Rust, local)

An AI agent that finds US airports where a terminal renovation is most likely to pay from
added capacity. Deterministic code computes every figure from a committed, sha256-checked
snapshot of public DOT/BTS and FAA data. The LLM only picks tools and writes the answer, and
a runtime check rejects any number in it that no tool returned. Method and trade-offs:
[DESIGN.md](DESIGN.md). Why Rust: a 300-line agent loop with no framework, one typed result per
tool that is both the analytics and the JSON the model reads, and one executable to hand over.

## Evaluation (no API key)

`cargo run --release -- eval --offline` -> 27 cases, 25 truths, 0 unstated, scripted replay 27/27.
27 cases in 11 categories ([evals/cases.json](evals/cases.json)): the brief's questions, follow-ups,
names, payback and profitability (thin-margin and cap stops), injection, unknown airports, declines.
Truths come from the tools, never typed ([evals/truths.md](evals/truths.md)); the replay drives the
real agent loop, tools, grounding check and scorer with a scripted model (harness self-check, not
model quality). Live eval (gpt-6.2-sol, 2026-12-09): 26/27 (96%), see [evals/live-result.md](evals/live-result.md).

## The brief's four questions (`airport brief`, no API key; full output in [evals/brief.txt](evals/brief.txt))

| Question | Answer from the data (traffic Sep 2025 to Aug 2026) |
|---|---|
| New England terminal candidates | Shortlist **PWM** (score 63.6), **BDL** (56.1), **BTV** (54.5). BOS (64.0) shows a possible airfield constraint; BGR scores highest (65.7) on growth alone (p95); its load factor (p72) and fare premium (p43) are below the p75 screen, so it is not shortlisted. BGR, BOS and PWM are a near tie. |
| LA vs Santa Ana congestion | **LAX 66.4 / 100, SNA 53.6 / 100** (mean national percentile of five indicators). LAX: 66,705 departures per runway (p97). SNA has a sourced cap of 12.2 million passengers a year. |
| Anchorage long-haul share | **29.2%** of all departures fly 3,000+ miles (25,608 of 87,705, cargo included), but 2.7% of passenger-service departures and 4.9% of domestic passenger flights. At 2,485 mi (4,000 km): 41.1%. |
| SFO unmet demand, and why | Rejected demand is not observable. Headroom deficit at an 85% load-factor target: **67,382 seats** (about 396 departures), 1 of 12 months above target; 850,127 seats at 80%, 0 at 90%. Why: load factor 81.7% (p87), fare premium p87, taxi-out p97, delays p85. |

Each ranked airport shows its operating cash per added passenger (PWM: $27.03 Form 127 revenue
x 31% margin = $8.40). Payback needs the investor's own capex and added passengers, e.g. PWM,
$200M, 300,000 a year: 79.4 years (range 55.1 to 124.1), undiscounted.

## Run

Rust 1.88+, run from `v3/`; data from `../data` (or `AIRPORT_DATA_DIR`). `OPENAI_API_KEY` for `serve`, `chat`, live `eval`.

```sh
cargo run --release -- brief                         # the four answers in full, offline
cargo run --release -- serve                         # web chat, mic, read-aloud; 127.0.0.1:8080 only
cargo run --release -- chat                          # the same agent in the terminal
cargo run --release -- eval [--offline] [--out FILE] # the eval set: truths only, or the live model
cargo run --release -- refresh [--check]             # rebuild the snapshot from the public sources
```

## Assignment -> where

| Asked for | Where |
|---|---|
| Public APIs | `refresh.rs`: Socrata, TranStats, FAA, OurAirports into a sha256-checked snapshot |
| Scoring | `scoring.rs` (demand score), `feasibility.rs` (screen beside it) |
| Most profitable | `payback.rs`: investor's capex and passengers, Form 127 revenue and margin |
| Reasoning, assumptions, uncertainty | the tool results (`assumptions`, `caveats`, near ties) |
| Follow-ups; chat and voice | `Session` in `agent.rs`; `serve` with `web/index.html` |
| Design | [DESIGN.md](DESIGN.md) |

Checks: `cargo test` (no key; unit tests recompute each method by hand, `tests/golden.rs` checks
`../tests/fixtures/frozen_outputs.json`) and `cargo clippy --all-targets -- -D warnings`. A deficit
or score is screening evidence, not a forecast or investment advice. Caps and gate counts
(`../data/reference/*.csv`) are hand-sourced, each with URL and date.
Size (measured, `wc -l`): src before `#[cfg(test)]` 4,644 (refresh 880, eval 248); tests 1,656 (in-file 1,473, `tests/` 183); web 216.
