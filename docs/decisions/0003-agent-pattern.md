# 0003. Agent pattern: tool calling over a small typed tool set

Date: 2026-12-06. Status: accepted.

## Context

The brief requires deterministic scoring and clear reasoning, plus conversational follow-ups.
The LLM must not compute numbers. Questions vary in wording but map to a few analyses: rank a
region, compare congestion, long-haul share, unmet demand, airport profile.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **Tool calling, 8 typed tools** | ~4 h | Each tool is tested and returns numbers with method, period and caveats; the model can chain tools and handle follow-ups | Only answers what the tools cover |
| Structured-output router (model picks one intent + slots, code does the rest) | ~3 h | Very predictable; easy to test | Rigid: multi-step questions and follow-ups need extra routing logic |
| Text-to-SQL over the snapshot | ~4 h | Answers any question the data can answer | Generated SQL is unreviewed logic; wrong joins look like right answers; hard to attach caveats; risky to expose |

## Decision

Tool calling with eight tools: `resolve_airports`, `list_region_airports`, `airport_profile`,
`rank_airports`, `compare_congestion`, `long_haul_share`, `unmet_demand`,
`live_airport_status`. Tool inputs use strict JSON schemas generated from Pydantic models.
A ninth, `payback_screen`, was added on 2026-12-08 (v2) for the profitability question.

## Consequences

- Numbers are only as good as tested code, and every answer can be traced to tool calls.
- A grounding check can compare numbers in the answer with tool output.
- New question types need a new tool. That is deliberate: a new analysis gets a definition and
  tests before the agent can use it.

## What would change it

Many ad-hoc analyst questions outside the tools. Then text-to-SQL over a read-only, documented
view could be added as a clearly labelled "exploratory" tool, never used for the score.
