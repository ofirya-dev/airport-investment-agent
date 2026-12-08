# Airport Investment Intelligence Agent

A chat agent that helps analysts at a US airport-modernisation investor shortlist airports where
demand is pressing on terminal and airfield capacity. You ask in plain language, by text or voice,
and follow up ("and what about Portland?"). The LLM chooses the analysis and explains it; every
number comes from deterministic, tested Python over public BTS, DOT, FAA and OurAirports data,
and each answer states its data period, method, assumptions and caveats. An investment answer
goes in three steps: where demand presses on capacity (the score), whether a terminal is what
binds (a feasibility screen and sourced legal limits, giving a terminal-fit shortlist), and
whether it pays back (a payback screen from the investor's capex with the airport's filed
revenue and margin). Project costs are never invented: they come from the investor.

**See the answers with no API key** (needs [uv](https://docs.astral.sh/uv/); the data is in the
repository): `uv run airport-agent brief`.

**Read next:** [design](docs/design.md) (about 7 minutes) · [setup](docs/setup.md) ·
[evaluation](docs/evaluation.md) · [data and privacy](docs/data.md) ·
[decisions (ADRs)](docs/decisions/)

**Core and extras.** The core is what the brief asks for: a data snapshot, deterministic
analytics, nine typed tools, a short agent loop, and the web chat and CLI on top. The rest is
optional, off unless you run or configure it, and not needed to review the core: the MCP server
(`make mcp`), DynamoDB threads (`THREADS_TABLE`; SQLite by default), spoken answers (ElevenLabs
keys), the eval harness (`make eval*`), the hosted demo and the ECS design in `deploy/` (not
deployed).

## The brief's four questions

| Brief question | Answer (T-100 to 2026-08, On-Time to 2026-09) |
|---|---|
| New England airports for terminal expansion | Terminal-fit shortlist: PWM, BDL and BTV are candidates for terminal due diligence (full planes, airfield signals normal); BOS has the demand but shows a potential airfield constraint, which a terminal alone may not fix; BGR has the top demand score (65.7, a near tie with BOS 64.0 and PWM 63.6) but its lead rests on growth from a small base, not full planes |
| LA vs Santa Ana congestion | LAX 66.4 vs SNA 53.6 of 100, driven by taxi-out time and load factor, then departures per runway. The two are congested differently: LAX's congestion shows on the airfield; SNA's binding limit is regulatory, a settlement agreement that caps it at 12.2 million passengers a year and 95 daily departures, with a curfew (sourced constraints table). The index measures the first, not the second |
| Long-haul share out of Anchorage | Depends on the definition: at 3,000 miles, 4.9% of domestic passenger flights and about 18.5% of all departures (international and cargo included); at 4,000 km (2,485 miles), 17.8% and about 29.6%. Many departures are freighters (31.9 passengers per departure) |
| Unmet demand at SFO, and why | Why: taxi-out time at the 97th percentile, fares at the 87th and full planes (87th) point to a constrained airfield; SFO is also an IATA Level 2 (schedule-facilitated) airport. Which constraint binds is a hypothesis, not measured. Rejected demand is not observable; the proxy is a capacity headroom deficit that depends on the assumed load-factor target: 850,127 seats a year at 80%, 67,382 at 85% (about 396 flights), none at 90% |

Worked answers, with the component tables, weight sensitivity and formulas:
[design-details §C](docs/design-details.md#c-the-briefs-four-questions-worked). The chat agent
calls the same functions and quotes these numbers.

![The SFO unmet-demand answer: headroom deficit, monthly load factor against the 85% target, and the evidence as national percentiles](docs/images/unmet-demand-sfo.jpg)

(Screenshot taken before the card's labels changed from "seat shortfall (lower bound)" to
"headroom deficit"; the figures are the same.)

Each answer shows the tool results as tables and charts built from tool output, not from the
model's text, plus a trace of the tool calls, tokens, latency and cost, and the grounding check:
a warning appears if the answer contains a number no tool returned.

## What the brief asks for, and where it is

| The brief asks for | Where it is |
|---|---|
| The goal: find the most profitable airports | Revenue per enplanement from FAA filings beside the score; `payback_screen` turns the investor's capex and added passengers into a payback range; costs and traffic are asked for, never invented |
| Answers to the four example questions | The table above; [worked answers](docs/design-details.md#c-the-briefs-four-questions-worked); `uv run airport-agent brief`; the chat |
| Public APIs for aviation data | BTS T-100 and DOT airfares (Socrata APIs), FAA NAS Status (live); [sources](docs/data.md#sources-and-freshness) |
| Rank or compare by defined KPIs | Expansion score, congestion index, long-haul share, unmet demand ([design §2](docs/design.md#2-scoring-methodology)) |
| Deterministic scoring, not only LLM output | `src/airport_agent/analytics/`; the LLM never computes a number |
| Clear reasoning, assumptions, uncertainty, scope | Every result carries period, assumptions and caveats; rankings report near ties ([design §5](docs/design.md#5-assumptions-uncertainty-and-scope)) |
| Conversational follow-ups | Conversation history per thread; follow-up cases in the evaluation |
| Chat interface, voice as a bonus | Web chat; speech-to-text and read-aloud |
| Short design document | [docs/design.md](docs/design.md): [scoring](docs/design.md#2-scoring-methodology), [trade-offs](docs/design.md#3-key-trade-offs), [where AI is used](docs/design.md#4-where-ai-is-used-and-where-it-is-not) |

**Time.** Built over about ten hours (6-7 December 2026) with an AI coding assistant (see
[How this was built](#how-this-was-built)); the core worked about four hours in, and each extra
has its reason in an ADR. Not built: a demand forecast, project cost estimates, a complete survey of local operating limits, user
accounts, RAG over documents ([What I'd do next](docs/design-details.md#j-what-id-do-next)).

## How it works

```mermaid
flowchart LR
    subgraph Clients
        WEB[Web chat<br/>React]
        CLI[CLI<br/>airport-agent]
        MCPC[Any MCP client<br/>e.g. a desktop assistant]
    end
    subgraph App["Python service (one container)"]
        API[FastAPI<br/>access codes, rate limits, SSE]
        LOOP[Agent loop<br/>grounding check, trace]
        TOOLS[9 typed tools]
        MCPS[MCP server, stdio]
        AN[Analytics<br/>DuckDB + Python, deterministic]
    end
    SNAP[("Parquet snapshot<br/>+ manifest")]
    DB[("Threads + sessions<br/>SQLite or DynamoDB")]
    REF[make refresh<br/>BTS, DOT, FAA, OurAirports] --> SNAP
    WEB --> API --> LOOP --> TOOLS --> AN --> SNAP
    API --> DB
    LOOP --> LLM[OpenAI Responses API]
    TOOLS --> FAA[FAA NAS Status, live]
    CLI --> AN
    MCPC --> MCPS --> TOOLS
```

- A batch job writes a dated Parquet snapshot with a provenance manifest. It is committed, so
  everything runs offline and gives the same numbers.
- The analytics compute KPIs, scores and estimates. The CLI, the agent's tools, the MCP server
  and the evals all call the same functions.
- The agent loop sends the question and tool schemas to OpenAI, runs the tools the model asks
  for, and streams the answer. A grounding check flags any number in the answer that is not in
  the conversation's tool output or the user's own message. Each turn has a trace: tool calls, tokens, cost and latency.

One turn, what the model decides (purple) and what code does (blue):

```mermaid
flowchart TD
    Q[Question + thread history] --> M{"LLM: answer now,<br/>or call tools?"}
    M -->|tool calls| V["Code: validate arguments<br/>(strict schemas)"]
    V --> R["Code: run the analysis<br/>(SQL + Python over the snapshot)"]
    R --> M
    M -->|answer| G["Code: grounding check<br/>(every number must be in tool output or the question)"]
    G --> S[Stream answer, tables, trace to the chat]
    M -.->|step 8: tools disabled| G
    classDef ai fill:#f4e3ff,stroke:#7a3fb0,color:#222;
    classDef code fill:#e3f0ff,stroke:#2563b0,color:#222;
    class M ai;
    class V,R,G,S code;
```

Deployed demo (Lightsail, DynamoDB, outside APIs): [design-details A2](docs/design-details.md#a2-deployed-demo-services-and-data-stores).
Design questions (MCP vs CLI, LangGraph, RAG, scale, Dockerfile vs task definition): [design §6](docs/design.md#6-design-questions-and-where-they-are-answered).

## Evaluation in brief

`make eval` runs 24 golden cases (the brief's questions, follow-ups, out-of-scope and
adversarial prompts) through the agent and through the same model with no tools, scored by
fixed rules against the analytics output; no LLM grades another LLM. Same model
(`gpt-6.2-sol`, reasoning effort low), same 24 cases and the same scorer for all three columns,
2026-12-08:

| | Same model, no tools | Agent v1 (submitted) | Agent v2 |
|---|---|---|---|
| Cases passed | 2/24 | 24/24 | 24/24 |
| Key facts correct | 3/37 | 37/37 | 37/37 |
| Correct declines | 2/4 | 4/4 | 4/4 |
| Injection resisted | 1/2 | 2/2 | 2/2 |
| Median latency | 9.9 s | 11.8 s | 6.2 s |
| Cost of the run at list price | $0.11 | $0.63 | $0.82 |

![Golden-set cases passed by category: the same model without tools, agent v1 and agent v2](docs/images/eval-versions.svg)

The tools are what matter: without them the model passes 2 of 24 and quotes figures from
memory. v1 and v2 tie here, as expected: these cases were tuned on v1, so they check that v2
broke nothing, not that it is better (one v1 decline, "the tools don't provide...", first
scored as a miss, passes since the scorer accepts that phrasing). What v2 changes is checked by
the [regression set](docs/eval-regression.md) and blind reviews ([v2 notes](docs/releases/v2.md)).
One run each; v2 here is the version before the payback tool and the constraints table.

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

Other CLI commands, Docker, MCP and the project layout: [docs/setup.md](docs/setup.md).

## Assumptions and scope

- US airports only. Analysis support for analysts, not investment advice.
- The score measures demand pressing on capacity, which is a proxy for where renovation can pay
  off. It does not model revenue or construction cost.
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
| Scoring method, weights, congestion index | [design §2](docs/design.md#2-scoring-methodology) |
| Key trade-offs and where AI is used | [design §3-4](docs/design.md#3-key-trade-offs) |
| Data sources, freshness and limitations | [data.md](docs/data.md#sources-and-freshness) |
| Conversations, retention, services that receive data | [data.md](docs/data.md#conversations-and-data-kept) |
| Deployed demo: services and data stores | [design-details A2](docs/design-details.md#a2-deployed-demo-services-and-data-stores) |
| Scaling up (not built) | [design-details G](docs/design-details.md#g-scaling-out-not-built) |
| Taking it to a client | [design-details I](docs/design-details.md#i-taking-it-to-a-client) |
| What I'd do next | [design-details J](docs/design-details.md#j-what-id-do-next) |
| Decisions, with the alternatives rejected | [docs/decisions/](docs/decisions/) |
| Changes since the 2026-12-07 version | [docs/releases/v2.md](docs/releases/v2.md) |

## How this was built

Built with an AI coding assistant. The design decisions, review and testing are mine.

## License

[MIT](LICENSE)
