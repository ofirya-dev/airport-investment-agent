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
[evaluation](docs/evaluation.md) · [data and privacy](docs/data.md) · [appendix](docs/appendix.md) (details, decisions)

## The brief's four questions

| Brief question | Answer (T-100 to 2026-08, On-Time to 2026-09) |
|---|---|
| New England airports for terminal expansion | **PWM, BDL, BTV, in that order**: candidates for terminal due diligence (demand scores 63.6, 56.1, 54.5; full planes, airfield signals normal). BOS (64.0) has the demand but shows a potential airfield constraint, which a terminal alone may not fix. BGR has the top score (65.7), but from growth on a small base, not full planes, so it screens as a weak demand signal. One ordering: feasibility status first, then demand score within it. Gate counts are supporting evidence only (BDL about 145,000 passengers a year per contact gate, BOS about 200,000) |
| LA vs Santa Ana congestion | **LAX is more congested: index 66.4 vs 53.6 of 100**, driven by taxi-out time and load factor, then departures per runway. SNA's binding limit is regulatory, not in the index: a settlement agreement caps it at 12.2 million passengers a year and 95 daily departures, with a curfew |
| Long-haul share out of Anchorage | **29.2% of all departures at 3,000 miles or more**, cargo included (T-100 segments, all carriers); 2.7% of passenger-service departures and 4.9% of domestic passenger flights. At 4,000 km (2,485 miles): 41.1%, 9.5% and 17.8%. About 96% of long-haul departures are cargo service (24,527 of 25,608) |
| Unmet demand at SFO, and why | **About 67,400 seats a year (about 396 flights) above the default 85% load-factor target**; 850,127 seats at an 80% target and none at 90% (sensitivity). This is a capacity headroom deficit: rejected demand is not observable. Why: full planes (87th percentile), fares at the 87th and taxi-out time at the 97th point to constrained supply, and SFO is an IATA Level 2 (schedule-facilitated) airport. Which constraint binds is a hypothesis, not measured |

Worked answers, with the component tables, weight sensitivity and formulas:
[appendix §C](docs/appendix.md#c-the-briefs-four-questions-worked). The chat agent
calls the same functions, shows tool results as tables and charts built from tool output (not
from the model's text), a trace of tool calls, tokens and cost, and a warning if the answer
contains a number no tool returned.

![The SFO unmet-demand answer: headroom deficit, monthly load factor against the 85% target, and the evidence as national percentiles](docs/images/unmet-demand-sfo.jpg)

## What the brief asks for, and where it is

| The brief asks for | Where it is |
|---|---|
| The goal: find the most profitable airports | Revenue per enplanement from FAA filings beside the score; `payback_screen` turns the investor's capex and added passengers into a payback range; costs and traffic are asked for, never invented |
| Answers to the four example questions | The table above; [worked answers](docs/appendix.md#c-the-briefs-four-questions-worked); `uv run airport-agent brief`; the chat |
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

**Scope.** To grade the brief, read eight files, 2,216 lines of Python: `analytics/scoring.py`,
`feasibility.py`, `constraints.py`, `payback.py`, `tools/catalog.py`, `agent/core.py`,
`grounding.py`, `prompt.py`. With the other analytics and tools, the brief's core is 4,354 lines.
Everything else supports it and can be skipped: data ingestion (1,200), the eval harness (1,289),
the web API and CLI, and 747 lines kept only so reviewers can try a hosted demo (`dynamo.py`,
`api/security.py`, `api/threads.py`, `api/voice.py`) with `deploy/`; none of it runs unless
configured. All of `src/`: 8,488 lines (`git ls-files` and `wc -l`, 2026-12-08).

**Extras, off by default:** DynamoDB threads (`THREADS_TABLE`), access codes and rate limits,
ElevenLabs voice, the eval harness (`make eval`, needs a key) and `deploy/` (optional deployment
material, [appendix A2](docs/appendix.md#a2-deployed-demo-services-and-data-stores)).
Cut on purpose: an MCP server and an eleven-model comparison ([appendix §8](docs/appendix.md#8-evaluation)).
Not built: a demand forecast, project costs, user accounts, RAG ([next](docs/appendix.md#j-what-id-do-next)).

## Evaluation in brief

`make eval` runs 24 golden cases (the brief's questions, follow-ups, out-of-scope and adversarial
prompts) through the agent (`gpt-6.2-sol`, reasoning effort low) and through the same model with
no tools (at the model's default effort), scored by fixed rules; no LLM grades another LLM. Agent 24/24 cases and 37/37 key facts;
no tools 2/24 and 3/37. Rerun on this version (2026-12-08): 24/24. The cases and the scorer were
adjusted while reading answers, so this is a regression set, not a benchmark; each scorer
correction is listed with the raw and re-scored results ([docs/evaluation.md](docs/evaluation.md), [regression set](evals/results/regression.md)).

## Run it

Requires [uv](https://docs.astral.sh/uv/) and GNU Make; the chat app also needs Node.js and an
OpenAI key (`OPENAI_API_KEY`, `OPENAI_MODEL` in `.env`).

```bash
make install
uv run airport-agent brief   # the four questions, offline, no key
make web && make serve       # chat on http://localhost:8000
make check                   # lint, types, tests (offline)
```

Docker, the `payback` command and the project layout: [docs/setup.md](docs/setup.md). Engineering
choices (MCP vs CLI, LangChain vs LangGraph, RAG, scaling, Dockerfile vs ECS):
[appendix](docs/appendix.md#engineering-choices-behind-this-build); [taking it to a client](docs/appendix.md#i-taking-it-to-a-client).

## License

[MIT](LICENSE)
