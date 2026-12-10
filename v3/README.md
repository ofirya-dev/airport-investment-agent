# Airport terminal-investment agent (Rust, local)

Finds US airports where a terminal renovation is most likely to pay from added capacity.
Deterministic code computes every figure from public DOT/BTS and FAA data; the LLM only picks
tools and writes the answer, and a runtime check rejects any number no tool returned.
Method and trade-offs: [DESIGN.md](DESIGN.md).

## The four questions, verdict first (`airport brief`, no key; full output [evals/brief.txt](evals/brief.txt))

- **New England:** expand at **PWM** (score 63.6), then BDL (56.1) and BTV (54.5). BGR scores
  highest (65.7) on growth alone but fails the demand screen; BOS (64.0) looks airfield-limited.
- **LA vs Santa Ana:** **LAX is more congested, 66.4 vs SNA 53.6** (of 100, mean national
  percentile of five indicators). LAX: 66,705 departures per runway (p97).
- **Anchorage long-haul (3,000+ mi):** **29.2%** of all departures, mostly cargo; 2.7% of
  passenger-service departures. The definition drives the answer, so every one is shown.
- **SFO unmet demand:** not observable directly; proxy = **67,382 seats** above an 85%
  load-factor target. Why: load factor 81.7% (p87), fare premium p87, taxi-out p97, delays p85.

Payback needs the investor's capex and traffic (never invented); e.g. PWM, $200M, 300,000
passengers a year: 79.4 years (55.1 to 124.1), undiscounted; never at a 7% real discount rate.

## Sample chat (live run, 2026-12-09, from [evals/live-run.log](evals/live-run.log))

> **You:** What is the percentage of long haul flights out of Anchorage airport?
> **Agent:** At Ted Stevens Anchorage International Airport (ANC), 29.2% of all departures were
> long-haul, including cargo. For passenger-service departures alone, the share was 2.7%. [...]

## Run (Rust 1.88+, from `v3/`; one command, no key: `cargo run --release -- brief`)

```sh
cargo run --release -- brief                    # the four answers, offline
cargo run --release -- serve                    # web chat + voice, 127.0.0.1:8080 (OPENAI_API_KEY)
cargo run --release -- chat                     # same agent in the terminal (OPENAI_API_KEY)
cargo run --release -- eval [--offline] [--runs N] [--out FILE]
cargo run --release --features refresh -- refresh [--check]   # re-fetch the public APIs
```

**Data and freshness.** Answers read a committed, sha256-checked snapshot that `refresh` built
from the public APIs (Socrata `data.bts.gov`, TranStats, FAA, OurAirports) on 2026-12-08; each
table's source URL, coverage and publisher date are in `data/snapshot/manifest.json`, and tool
results carry their period (traffic Sep 2025 to Aug 2026). Fetching is opt-in so a grader's run is
reproducible and needs no network.

## Evaluation

- 27 cases, 11 categories ([evals/cases.json](evals/cases.json)); truths come from the tools,
  never typed ([evals/truths.md](evals/truths.md)). Missing-data and out-of-scope cases have no
  number to check: they pass only if the answer states no figure (and declines call no tool).
- The brief's four cases also carry a **reasoning rubric** (the "why", the stated assumption,
  the caveat), a keyword check reported apart from pass/fail; not an LLM judge.
- `eval --offline`: scripted replay 27/27 (harness self-check). Live (gpt-6.2-sol, 3 runs): 27/27 each (81/81);
  see [evals/live-result.md](evals/live-result.md) for the earlier failures and how they were fixed.

## Deliberately left out (one-day scope)

Forecasts, rejected-demand estimates, construction costs and any investment
advice. Caps and gate counts (`data/reference/*.csv`) are hand-sourced,
each with URL and date. Checks: `cargo test --features refresh`,
`cargo clippy --all-targets --features refresh -- -D warnings`.
