# Airport Investment Intelligence Agent

An AI agent that helps investment analysts find US airports where terminal and capacity
investment is most likely to pay off. It answers questions such as:

- Which airports in New England are strong candidates for terminal expansion?
- How do LAX and Santa Ana (SNA) compare on congestion?
- What share of flights out of Anchorage are long-haul?
- What is the unmet flight demand at SFO, and why?

Every number comes from deterministic analytics over public US aviation data (BTS, DOT, FAA).
The LLM decides which analysis to run, handles follow-up questions and explains the results,
including the assumptions and uncertainty behind them.

> **Status:** in development. The design, data sources, scoring methodology and delivery
> phases are in [docs/plan.md](docs/plan.md).

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and GNU Make.

```bash
make install   # create .venv with locked dependencies
make check     # lint, type-check and test
```

Answer the brief's four example questions from the committed data snapshot, with no LLM and no
API key:

```bash
uv run airport-agent brief
uv run airport-agent rank --region new-england
uv run airport-agent congestion LAX SNA
uv run airport-agent long-haul ANC --threshold 3000
uv run airport-agent unmet-demand SFO --target-load-factor 0.85
```

Add `--json` for machine-readable output. `make refresh` rebuilds the snapshot from the public
sources.

## Project layout

```
data/snapshot/       committed Parquet snapshot + provenance manifest
src/airport_agent/   application code (data ingestion, analytics, CLI)
tests/               test suite
docs/                plan, design document and architecture decisions
```

## How this was built

Built with an AI coding assistant. The design decisions, review and testing are mine.

## License

[MIT](LICENSE)
