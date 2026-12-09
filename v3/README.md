# Airport terminal-investment agent (Rust, local)

An AI agent that finds US airports where a terminal renovation is most likely to pay from
added capacity. Deterministic code computes every figure from a committed, sha256-checked
snapshot of public DOT/BTS and FAA data. The LLM only picks tools and writes the answer, and
a runtime check rejects any number in it that no tool returned. Method and trade-offs:
[DESIGN.md](DESIGN.md). It ships as one 8 MB executable, no Python; `brief` runs in 0.4 s.

## The brief's four questions (output of `airport brief`, no API key)

| Question | Answer from the data (traffic Sep 2025 to Aug 2026) |
|---|---|
| New England terminal candidates | Shortlist **PWM** (score 63.6), **BDL** (56.1), **BTV** (54.5). BOS (64.0) shows a possible airfield constraint; BGR has the top score (65.7) but a weak demand signal. BGR, BOS and PWM are a near tie. |
| LA vs Santa Ana congestion | **LAX 66.4 / 100, SNA 53.6 / 100** (mean national percentile of five indicators). LAX: 66,705 departures per runway (p97). SNA has a sourced cap of 12.2 million passengers a year. |
| Anchorage long-haul share | **29.2%** of all departures fly 3,000+ miles (25,608 of 87,705, cargo included), but 2.7% of passenger-service departures and 4.9% of domestic passenger flights. At 2,485 mi (4,000 km): 41.1%. |
| SFO unmet demand, and why | Rejected demand is not observable. Headroom deficit at an 85% load-factor target: **67,382 seats** (about 396 departures), 1 of 12 months above target; 850,127 seats at 80%, 0 at 90%. Why: load factor 81.7% (p87), fare premium p87, taxi-out p97, delays p85. |

Payback needs the investor's own capex and added passengers, e.g. PWM, $200M, 300,000 a year:
79.4 years (range 55.1 to 124.1), undiscounted, on Form 127 revenue and margin.

## Run

Needs Rust 1.88 or newer. Run from `v3/`; data is read from `../data` (or `AIRPORT_DATA_DIR`).
Set `OPENAI_API_KEY` for `serve`, `chat` and the live `eval`; the rest needs no key.

```sh
cargo run --release -- brief                         # the four answers in full, offline
cargo run --release -- serve                         # web chat + voice at http://127.0.0.1:8080
cargo run --release -- chat                          # the same agent in the terminal
cargo run --release -- eval [--offline] [--out FILE] # the eval set: truths only, or the live model
cargo run --release -- refresh [--check]             # rebuild the snapshot from the public sources
```

`serve` answers on 127.0.0.1 only; it has question buttons, a mic and read-aloud.

## Assignment -> where

| Asked for | Where |
|---|---|
| Public APIs | `refresh.rs`: Socrata, TranStats, FAA, OurAirports into a sha256-checked snapshot |
| Scoring | `scoring.rs` (demand score), `feasibility.rs` (screen beside it) |
| Most profitable | `payback.rs`: investor's capex and passengers, Form 127 revenue and margin |
| Reasoning, assumptions, uncertainty | the tool results (`assumptions`, `caveats`, near ties) |
| Follow-ups; chat and voice | `Session` in `agent.rs`; `serve` with `web/index.html` |
| Design | [DESIGN.md](DESIGN.md) |

Size (lines before `#[cfg(test)]`): agent, tools, grounding, analytics, server and eval about
3,500; `refresh.rs` + `refresh/files.rs` (snapshot rebuild only) about 900; tests about 1,500.

## Check and limits

- `cargo test` (no key) and `cargo clippy --all-targets -- -D warnings`. Unit tests recompute
  each method by hand from the snapshot rows; `tests/golden.rs` compares results with
  `../tests/fixtures/frozen_outputs.json` (regenerate only for an intended method change).
- Evaluation: `cargo test` checks the 16 cases in `evals/cases.json` offline; `eval --offline`
  writes `evals/truths.md` (every truth from the tools, and whether the tool text states it). The
  live run, `cargo run --release -- eval --out evals/results.md`, needs `OPENAI_API_KEY`.
- A deficit or a score is screening evidence, not a forecast or investment advice. Caps and
  gate counts (`../data/reference/*.csv`) are hand-sourced, each with URL and date.
