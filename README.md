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

## Project layout

```
src/airport_agent/   application code
tests/               test suite
docs/                plan, design document and architecture decisions
```

## How this was built

Built with an AI coding assistant. The design decisions, review and testing are mine.

## License

[MIT](LICENSE)
