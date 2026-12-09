# Airport terminal-investment agent (Rust, local)

An AI agent that finds US airports where a terminal renovation is most likely to pay from
added capacity. Deterministic code computes every figure from a committed, sha256-checked
snapshot of public DOT/BTS and FAA data. The LLM only picks tools and writes the answer, and
a runtime check rejects any number in it that no tool returned. Method and trade-offs:
[DESIGN.md](DESIGN.md).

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

Needs Rust 1.85+. Run from `v3/`; data is read from `../data` (or `AIRPORT_DATA_DIR`).

```sh
cargo run --release -- brief              # the four answers in full, offline
OPENAI_API_KEY=<key> cargo run --release -- serve    # web chat + voice at http://127.0.0.1:8080
OPENAI_API_KEY=<key> cargo run --release -- chat     # the same agent in the terminal
cargo run --release -- refresh [--out DIR] [--only T] # rebuild the snapshot from the sources
```

`chat` accepts everyday names ("LA", "Santa Ana"): the agent resolves them to codes and
says which airport it picked. `OPENAI_MODEL` selects the model.

`serve` is local only (127.0.0.1; foreign Host or Origin is refused). It has the four
questions as buttons, a mic (OpenAI transcription) and read-aloud (the browser's voice).
`refresh` rebuilds all eight tables from their public sources (Socrata APIs, TranStats,
FAA, OurAirports; Form 127 from the CATS exports in `../data/raw/cats`), then rewrites
`manifest.json`; `refresh --check` says whether the API tables are older than the source.

## Check

```sh
cargo test; cargo clippy --all-targets -- -D warnings
```

- Unit tests recompute each method by hand from the snapshot rows: payback = capex / annual
  operating cash, the deficit from monthly T-100 rows, long-haul shares from segment rows.
- `tests/golden.rs` compares results with `../tests/fixtures/frozen_outputs.json`, the committed
  expected results for the brief's questions. Regenerate it only for an intended method change.

## Limitations

- The chat loop, tools, server and grounding check are tested offline; no test calls the
  live model.
- A deficit or a score is screening evidence, not a forecast or investment advice.
- Caps and gate counts (`../data/reference/*.csv`) are hand-sourced, each with URL and date.
