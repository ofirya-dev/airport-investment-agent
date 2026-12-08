# Airport Investment Intelligence Agent

A chat agent that helps analysts at a US airport-modernisation investor shortlist airports where
demand is pressing on terminal and airfield capacity. You ask in plain language, by text or voice,
and follow up ("and what about Portland?"). The LLM chooses the analysis and explains it; every
number comes from deterministic, tested Python over public BTS, DOT, FAA and OurAirports data,
and each answer states its data period, method, assumptions and caveats. A congested airport
is not necessarily a good terminal investment: the limit that binds may be runways, slots or a
legal cap, which a bigger terminal does not lift. So an investment answer goes in three steps:
where demand presses on capacity (the score), whether a terminal is what binds (a feasibility
screen and sourced legal limits, giving a terminal-fit shortlist), and whether it pays back (a
payback screen from the investor's capex with the airport's filed revenue and margin). Project
costs are never invented: they come from the investor.

**See the answers with no API key** (needs [uv](https://docs.astral.sh/uv/); the data is in the
repository): `uv run airport-agent brief`.

**Read next:** [design](docs/design.md) (about 6 minutes) · [setup](docs/setup.md) ·
[evaluation](docs/evaluation.md) · [data and privacy](docs/data.md) ·
[decisions](docs/decisions.md)

## The brief's four questions

| Brief question | Answer (T-100 to 2026-08, On-Time to 2026-09) |
|---|---|
| New England airports for terminal expansion | Terminal-fit shortlist: PWM, BDL and BTV are candidates for terminal due diligence (full planes, airfield signals normal); BOS has the demand but shows a potential airfield constraint, which a terminal alone may not fix; BGR has the top demand score (65.7, a near tie with BOS 64.0 and PWM 63.6) but its lead rests on growth from a small base, not full planes. Gate counts, as evidence only (throughput, not measured use): BDL 22 contact gates as of FY2025, about 145,000 passengers a year per gate, though three more gates opened in January 2026; BOS 105 contact gates, about 200,000; PWM 14 gates counting ground-loaded ones, so not comparable with those. MHT, ORH and BTV have no sourced count |
| LA vs Santa Ana congestion | LAX 66.4 vs SNA 53.6 of 100, driven by taxi-out time and load factor, then departures per runway. The two are congested differently: LAX's congestion shows on the airfield; SNA's binding limit is regulatory, a settlement agreement that caps it at 12.2 million passengers a year and 95 daily departures, with a curfew (sourced constraints table). The index measures the first, not the second |
| Long-haul share out of Anchorage | Depends on the definition. Counted route by route (T-100 segments, all carriers): at 3,000 miles, 29.2% of all departures, cargo included, but 2.7% of passenger-service departures and 4.9% of domestic passenger flights; at 4,000 km (2,485 miles), 41.1%, 9.5% and 17.8%. About 96% of long-haul departures are cargo service (24,527 of 25,608) |
| Unmet demand at SFO, and why | Why: taxi-out time at the 97th percentile, fares at the 87th and full planes (87th) point to a constrained airfield; SFO is also an IATA Level 2 (schedule-facilitated) airport. Which constraint binds is a hypothesis, not measured. Rejected demand is not observable; the proxy is a capacity headroom deficit that depends on the assumed load-factor target: 850,127 seats a year at 80%, 67,382 at 85% (about 396 flights), none at 90% |

Worked answers, with the component tables, weight sensitivity and formulas:
[design-details §C](docs/design-details.md#c-the-briefs-four-questions-worked). The chat agent
calls the same functions and quotes these numbers, shows the tool results as tables and charts
built from tool output (not from the model's text), a trace of tool calls, tokens and cost, and
a warning if the answer contains a number no tool returned.

![The SFO unmet-demand answer: headroom deficit, monthly load factor against the 85% target, and the evidence as national percentiles](docs/images/unmet-demand-sfo.jpg)

## What the brief asks for, and where it is

| The brief asks for | Where it is |
|---|---|
| The goal: find the most profitable airports | Revenue per enplanement from FAA filings beside the score; `payback_screen` turns the investor's capex and added passengers into a payback range; costs and traffic are asked for, never invented |
| Answers to the four example questions | The table above; [worked answers](docs/design-details.md#c-the-briefs-four-questions-worked); `uv run airport-agent brief`; the chat |
| Public APIs for aviation data | BTS T-100 and DOT airfares (Socrata APIs), FAA NAS Status (live); [sources](docs/data.md#sources-and-freshness) |
| Rank or compare by defined KPIs | Expansion score, congestion index, long-haul share, unmet demand ([design §1](docs/design.md#1-scoring-methodology)) |
| Deterministic scoring, not only LLM output | `src/airport_agent/analytics/`; the LLM never computes a number |
| Clear reasoning, assumptions, uncertainty, scope | Every result carries period, assumptions and caveats; rankings report near ties ([design §5](docs/design.md#5-assumptions)) |
| Conversational follow-ups | Conversation history per thread; follow-up cases in the evaluation |
| Chat interface, voice as a bonus | Web chat; speech-to-text and read-aloud |
| Short design document | [docs/design.md](docs/design.md): [scoring](docs/design.md#1-scoring-methodology), [trade-offs](docs/design.md#2-key-trade-offs), [where AI is used](docs/design.md#3-where-ai-is-used-and-where-it-is-not) |

**Time.** Built over about ten hours (6-7 December 2026) with an AI coding assistant (see
[How this was built](#how-this-was-built)); the core worked about four hours in. Not built: a
demand forecast, project cost estimates, a complete survey of local operating limits, user
accounts, RAG over documents ([What I'd do next](docs/design-details.md#j-what-id-do-next)).

## Scope

**Review the core in eight files (about 2,150 lines):** the score
(`analytics/scoring.py`), the terminal screen and legal caps (`feasibility.py`,
`constraints.py`), the payback (`payback.py`), the tools (`tools/catalog.py`), the agent loop,
number check and prompt (`agent/core.py`, `grounding.py`, `prompt.py`). Everything the brief
asks for is in those files plus the data snapshot, the web chat and the CLI.

**Extras, each off by default and there for one reason:**
- DynamoDB threads (`THREADS_TABLE`; SQLite otherwise): the hosted demo runs on a container
  whose disk does not survive a restart.
- Access codes, rate limits and voice limits (`api/security.py`): the demo is public and calls
  a paid model.
- Spoken answers (ElevenLabs keys): the brief's voice bonus.
- The eval harness (`make eval`, `make eval-regression`): how prompt and tool changes were
  checked; it needs a key and is run by hand.
- `deploy/`: the DynamoDB template the demo uses, and an ECS task definition kept as a design,
  not deployed.

**Cut on purpose:** an MCP server and an eleven-model comparison, built in the 2026-12-07 version
and removed to keep to the brief ([decisions §8-9](docs/decisions.md#8-evaluation)). **Partly added:** terminal gate counts for 10 airports
(`data/reference/terminal_gates.csv`, each from an operator report, bond statement, master plan
or operator page, with its date and limitations), shown as passengers per gate beside the result and never scored. Gate capacity and use
are still missing ([design-details J](docs/design-details.md#j-what-id-do-next)).

## How it works

The LLM chooses the analysis and explains it; code computes every number. A batch job writes a
dated Parquet snapshot of public data with a provenance manifest; deterministic analytics
(DuckDB and Python) compute the KPIs and scores; nine typed tools expose them to a short agent
loop on the OpenAI Responses API, and the same functions serve the CLI and the
evals. Diagrams of the system and of one turn: [design §4](docs/design.md#4-architecture) and
[§3](docs/design.md#3-where-ai-is-used-and-where-it-is-not). Deployed demo (Lightsail, DynamoDB,
outside APIs): [design-details A2](docs/design-details.md#a2-deployed-demo-services-and-data-stores).
Design questions (MCP vs CLI, LangChain vs LangGraph, RAG, many services and agents, AI
engineering practices, Dockerfile vs ECS task definition):
[design §6](docs/design.md#6-design-questions).

## Evaluation in brief

`make eval` runs 24 golden cases (the brief's questions, follow-ups, out-of-scope and
adversarial prompts) through the agent and through the same model with no tools, scored by
fixed rules against the analytics output; no LLM grades another LLM. Same model
(`gpt-6.2-sol`, reasoning effort low), same 24 cases and the same scorer, 2026-12-08:

| | Same model, no tools | Agent |
|---|---|---|
| Cases passed | 2/24 | 24/24 |
| Key facts correct | 3/37 | 37/37 |
| Correct declines | 2/4 | 4/4 |
| Injection resisted | 1/2 | 2/2 |
| Median latency | 9.9 s | 6.2 s |
| Cost of the run at list price | $0.11 | $0.82 |

The tools are what matter: without them the model passes 2 of 24 and quotes figures from
memory. Rerun on this version (route-level long-haul and gate counts, 2026-12-08): 23/24 as
scored, 24/24 once "doesn't show" was added to the decline phrases (the one miss was a correct
decline), key facts 37/37, median 9.9 s. One run each. The same comparison against the 2026-12-07 version, and the targeted
[regression set](docs/eval-regression.md), are in [docs/evaluation.md](docs/evaluation.md).

The 24 cases are a regression set, not a benchmark: the prompt and scorer were tuned while
reading them. Other models, cost, the regression set and what these numbers do not show:
[docs/evaluation.md](docs/evaluation.md).

## Run it

Requires [uv](https://docs.astral.sh/uv/) and GNU Make; the chat app also needs Node.js and an
OpenAI key (`OPENAI_API_KEY`, `OPENAI_MODEL` in `.env`).

```bash
make install
uv run airport-agent brief   # the four questions, offline, no key
make web && make serve       # chat on http://localhost:8000
make check                   # lint, types, tests (offline)
```

Other CLI commands, Docker and the project layout: [docs/setup.md](docs/setup.md).

## Assumptions

- US airports only. Analysis support for analysts, not investment advice.
- The score measures demand pressing on capacity, a proxy for where renovation can pay off.
  Profitability is a separate step: `payback_screen` uses the airport's filed revenue and margin
  with the investor's own capex and added passengers, which the data cannot supply.
- Default parameters are assumptions and can be changed: the weights, the 100,000-passenger
  universe, the 3,000-mile long-haul threshold and the 85% target load factor.
- Unmet demand is answered with a proxy, the capacity headroom deficit against an assumed load
  factor: travellers turned away are not in any public data, so it is not a count or a lower
  bound of rejected demand.
- The feasibility screen and the provisional flag use stated, uncalibrated thresholds (75th
  percentile; 80% weighted coverage). Missing-data bounds are not confidence intervals.
- Legal and regulatory limits (slots, caps, curfews, perimeter rules) come from a short table of
  20 sourced rows (`data/reference/binding_constraints.csv`); an airport not in it is "not
  checked", never "unconstrained". Other outside facts appear only as background to verify.

## More

| Topic | Where |
|---|---|
| Scoring method, weights, congestion index | [design §1](docs/design.md#1-scoring-methodology) |
| Key trade-offs and where AI is used | [design §2-3](docs/design.md#2-key-trade-offs) |
| Data sources, freshness and limitations | [data.md](docs/data.md#sources-and-freshness) |
| Conversations, retention, services that receive data | [data.md](docs/data.md#conversations-and-data-kept) |
| Deployed demo: services and data stores | [design-details A2](docs/design-details.md#a2-deployed-demo-services-and-data-stores) |
| Scaling up (not built) | [design-details G](docs/design-details.md#g-scaling-out-not-built) |
| Taking it to a client | [design-details I](docs/design-details.md#i-taking-it-to-a-client) |
| What I'd do next | [design-details J](docs/design-details.md#j-what-id-do-next) |
| Decisions, with the alternatives considered | [docs/decisions.md](docs/decisions.md) |
| Changes since the 2026-12-07 version | [docs/releases/v2.md](docs/releases/v2.md) |

## How this was built

Built with an AI coding assistant. The design decisions, review and testing are mine.

## License

[MIT](LICENSE)
