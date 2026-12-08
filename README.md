# Airport Investment Intelligence Agent

A chat agent that helps analysts at a US airport-modernisation investor shortlist airports where
demand is pressing on terminal and airfield capacity. You ask in plain language, by text or voice,
and follow up ("and what about Portland?"). The LLM chooses the analysis and explains it; every
number comes from deterministic, tested Python over public BTS, DOT, FAA and OurAirports data, and
each answer states its data period, method, assumptions and caveats. An investment answer goes in
three steps: where demand presses on capacity (the score), whether a terminal is what binds (a
feasibility screen and sourced legal limits, giving a terminal-fit shortlist), and whether it pays
back (a payback screen from the investor's capex with the airport's filed revenue and margin).
Project costs are never invented: they come from the investor.

**See the answers with no API key** (needs [uv](https://docs.astral.sh/uv/); the data is in the
repository): `uv run airport-agent brief`.

**Read next:** [design](docs/design.md) (about 6 minutes) · [setup](docs/setup.md) ·
[evaluation](docs/evaluation.md) · [data and privacy](docs/data.md) · [decisions](docs/decisions.md)

## The brief's four questions

| Brief question | Answer (T-100 to 2026-08, On-Time to 2026-09) |
|---|---|
| New England airports for terminal expansion | The answer is the terminal-fit shortlist; the score only orders demand pressure and is one input to it. PWM, BDL and BTV are candidates for terminal due diligence (full planes, airfield signals normal); BOS has the demand but shows a potential airfield constraint, which a terminal alone may not fix; BGR has the top demand score (65.7, a near tie with BOS 64.0 and PWM 63.6) but its lead rests on growth from a small base, not full planes. Gate counts, as evidence only (throughput, not measured use): BDL 22 contact gates as of FY2025, about 145,000 passengers a year per gate, though three more gates opened in January 2026; BOS 105 contact gates, about 200,000; PWM 14 gates counting ground-loaded ones, so not comparable with those. MHT, ORH and BTV have no sourced count |
| LA vs Santa Ana congestion | LAX 66.4 vs SNA 53.6 of 100, driven by taxi-out time and load factor, then departures per runway. The two are congested differently: LAX's congestion shows on the airfield; SNA's binding limit is regulatory, a settlement agreement that caps it at 12.2 million passengers a year and 95 daily departures, with a curfew (sourced constraints table). The index measures the first, not the second |
| Long-haul share out of Anchorage | Depends on the definition. Counted route by route (T-100 segments, all carriers): at 3,000 miles, 29.2% of all departures, cargo included, but 2.7% of passenger-service departures and 4.9% of domestic passenger flights; at 4,000 km (2,485 miles), 41.1%, 9.5% and 17.8%. About 96% of long-haul departures are cargo service (24,527 of 25,608) |
| Unmet demand at SFO, and why | Why: taxi-out time at the 97th percentile, fares at the 87th and full planes (87th) point to a constrained airfield; SFO is also an IATA Level 2 (schedule-facilitated) airport. Which constraint binds is a hypothesis, not measured. Rejected demand is not observable; the proxy is a capacity headroom deficit that depends on the assumed load-factor target: 850,127 seats a year at 80%, 67,382 at 85% (about 396 flights), none at 90%. A spill model would give turned-away passengers as a range, but needs a demand variability that no public data gives, so the target sensitivity is shown instead |

Worked answers, with the component tables, weight sensitivity and formulas:
[design-details §C](docs/design-details.md#c-the-briefs-four-questions-worked). The chat agent
calls the same functions, shows tool results as tables and charts built from tool output (not
from the model's text), a trace of tool calls, tokens and cost, and a warning if the answer
contains a number no tool returned.

![The SFO unmet-demand answer: headroom deficit, monthly load factor against the 85% target, and the evidence as national percentiles](docs/images/unmet-demand-sfo.jpg)

## What the brief asks for, and where it is

| The brief asks for | Where it is |
|---|---|
| The goal: find the most profitable airports | Revenue per enplanement from FAA filings beside the score; `payback_screen` turns the investor's capex and added passengers into a payback range; costs and traffic are asked for, never invented |
| Answers to the four example questions | The table above; [worked answers](docs/design-details.md#c-the-briefs-four-questions-worked); `uv run airport-agent brief`; the chat |
| Public APIs for aviation data | BTS T-100 and DOT airfares (Socrata APIs), FAA NAS Status (live); [sources](docs/data.md#sources-and-freshness) |
| Rank or compare by defined KPIs | Expansion score, congestion index, long-haul share, unmet demand ([design §1](docs/design.md#1-scoring-methodology)) |
| Deterministic scoring, not only LLM output | `src/airport_agent/analytics/`; the LLM never computes a number |
| Clear reasoning, assumptions, uncertainty, scope | Every result carries period, assumptions and caveats; rankings report near ties ([design §4-5](docs/design.md#5-assumptions)) |
| Conversational follow-ups | Conversation history per thread; follow-up cases in the evaluation |
| Chat interface, voice as a bonus | Web chat; speech-to-text and read-aloud |
| Short design document | [docs/design.md](docs/design.md): [scoring](docs/design.md#1-scoring-methodology), [trade-offs](docs/design.md#2-key-trade-offs), [where AI is used](docs/design.md#3-where-ai-is-used-and-where-it-is-not), [limits](docs/design.md#4-evaluation-and-limits) |

## Time and scope

**Time.** The first version was built on 6-7 December 2026 with an AI coding assistant;
review-driven changes followed on 8 December ([changes](docs/releases/v2.md)). The design
decisions, review and testing are mine.

**Scope.** To grade the brief, read eight files, 2,188 lines of Python: `analytics/scoring.py`,
`feasibility.py`, `constraints.py`, `payback.py`, `tools/catalog.py`, `agent/core.py`,
`grounding.py`, `prompt.py`. With the other analytics and tools, the brief's core is 4,501 lines.
Everything else supports it and can be skipped: data ingestion (1,201), the eval harness (1,312),
the web API and CLI, and 755 lines kept only so reviewers can try a hosted demo (`dynamo.py`,
`api/security.py`, `api/threads.py`, `api/voice.py`) with `deploy/`; none of it runs unless
configured. All of `src/`: 8,694 lines (`git ls-files` and `wc -l`, 2026-12-08).

**Extras, off by default:** DynamoDB threads (`THREADS_TABLE`), access codes and rate limits,
ElevenLabs voice, the eval harness (`make eval`, needs a key) and `deploy/` (optional deployment
material, [design-details A2](docs/design-details.md#a2-deployed-demo-services-and-data-stores)).
Cut on purpose: an MCP server and an eleven-model comparison ([decisions §8](docs/decisions.md#8-evaluation)).
Not built: a demand forecast, project costs, user accounts, RAG ([next](docs/design-details.md#j-what-id-do-next)).

## Evaluation in brief

`make eval` runs 24 golden cases (the brief's questions, follow-ups, out-of-scope and adversarial
prompts) through the agent and through the same model (`gpt-6.2-sol`, reasoning effort low) with
no tools, scored by fixed rules; no LLM grades another LLM. Agent 24/24 cases and 37/37 key facts;
no tools 2/24 and 3/37. Rerun on this version (2026-12-08): 24/24. The cases and the scorer were
adjusted while reading answers, so this is a regression set, not a benchmark; each scorer
correction is listed with the raw and re-scored results ([docs/evaluation.md](docs/evaluation.md), [regression set](docs/eval-regression.md)).

## Run it

Requires [uv](https://docs.astral.sh/uv/) and GNU Make; the chat app also needs Node.js and an
OpenAI key (`OPENAI_API_KEY`, `OPENAI_MODEL` in `.env`).

```bash
make install
uv run airport-agent brief   # the four questions, offline, no key
make web && make serve       # chat on http://localhost:8000
make check                   # lint, types, tests (offline)
```

Other CLI commands, Docker and the project layout: [docs/setup.md](docs/setup.md). Design
questions (MCP vs CLI, LangChain vs LangGraph, RAG, scaling, Dockerfile vs ECS):
[decisions appendix](docs/decisions.md#appendix-design-questions). Scaling and taking it to a
client: [design-details G](docs/design-details.md#g-scaling-out-not-built) and
[I](docs/design-details.md#i-taking-it-to-a-client).

## License

[MIT](LICENSE)
