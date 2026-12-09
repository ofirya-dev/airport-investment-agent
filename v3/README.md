# Airport investment agent, v3 (Rust, local)

Finds US airports where a terminal renovation is most likely to pay from added capacity.
Every figure comes from deterministic code over a committed, sha256-checked data snapshot.
The LLM only chooses tools and writes the answer, and a runtime check rejects any number
in that answer that no tool returned.

v3 is a lean local port of v2's method (Python, branch `feature/quality-release`). It has no
web UI, hosting, database or deploy files. See [DESIGN.md](DESIGN.md) for the method and
the trade-offs.

## Run

Needs Rust 1.85+ (edition 2024). Run all commands from `v3/`.

```powershell
cargo run --release -- brief
```

This answers the brief's four questions offline, with no API key.

```powershell
$env:OPENAI_API_KEY = "<your key>"; cargo run --release -- chat
```

`chat` is a stdin conversation that uses tools. `OPENAI_MODEL` is optional. Type `exit` to quit.

The data folder defaults to `../data` (`snapshot/*.parquet`, `reference/*.csv`). Set
`AIRPORT_DATA_DIR` to use another folder.

## Check

```powershell
cargo build --release; cargo test; cargo clippy --all-targets -- -D warnings
```

`tests/frozen.rs` compares v3 with v2's frozen outputs in `../tests/fixtures/frozen_outputs.json`:
scores, component percentiles, ranks, feasibility statuses, terminal-fit order, near ties,
congestion, the SFO deficit and paybacks. It also checks that `brief` prints v2's figures.

## Layout (`src/`)

| File | Role |
|---|---|
| `model.rs` | shared types: snapshot rows, KPI table, `Ctx` |
| `data.rs`, `reference.rs` | Parquet snapshot (sha256-checked); sourced caps and gate counts (CSV) |
| `kpis.rs`, `revenue.rs` | trailing-12-month KPIs and national percentiles; Form 127 revenue per enplanement |
| `scoring.rs`, `feasibility.rs`, `geography.rs` | demand score, weight sensitivity, feasibility screen, terminal-fit order |
| `congestion.rs`, `long_haul.rs`, `unmet.rs`, `payback.rs` | the other analytics |
| `tools.rs`, `agent.rs`, `grounding.rs` | typed tools, Responses API loop, number-grounding check |
| `brief.rs` | the four example questions |

## Data

The data are public US DOT/BTS and FAA tables, listed with URL and coverage in
`../data/snapshot/manifest.json`. Caps and gate counts each carry a source URL and the date
they were checked. The snapshot is v2's; v3 reads it and never refreshes it.
