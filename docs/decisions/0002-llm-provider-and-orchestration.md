# 0002. LLM provider and orchestration: OpenAI with an own loop

Date: 2026-12-06. Status: accepted.

## Context

The agent needs function calling with strict schemas, streaming, and a loop of at most a few
steps: call the model, run the tools it asks for, repeat. There are no long-running flows,
branches or human approvals mid-flow. The loop must be easy for a reviewer to read and trace.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **OpenAI Responses API + own loop** | ~3 h | Short and fully visible; exact control of steps, streaming, grounding and trace | We maintain the loop; no built-in tracing UI |
| OpenAI Agents SDK | ~2 h | Handoffs, guardrails and tracing built in | Extra abstraction; tracing goes to OpenAI's dashboard by default; less control over event format |
| LangGraph | ~4 h | Checkpoints, branching graphs, human-in-the-loop | Built for long, branching flows we do not have; more concepts to read |
| LangChain | ~3 h | Many integrations | Heavy indirection and frequent API changes for a simple loop |
| Semantic Kernel | ~4 h | Good fit for .NET/Azure shops | Python SDK less common; more ceremony |
| PydanticAI | ~2 h | Typed tools from Pydantic models, provider-agnostic | Another dependency to learn for a loop we can write in a page |

Provider: OpenAI was chosen for mature function calling with strict structured outputs. Azure
OpenAI exposes the same API, so it can be used through configuration (endpoint and key) for
clients that need data residency or an Azure contract.

## Model

The agent needs reliable tool calls and short answers, not long reasoning: the tools do the
analysis. Candidates from OpenAI, from BenchLM data as of 2026-12-06 (agentic ranking across
labs, and list prices without caching or batch discounts):

| Model | Agentic score (rank) | USD per 1M tokens in / out | Our 24 cases as the agent (2026-12-07) | Median latency | Cost of that run |
|---|---|---|---|---|---|
| GPT-6.2 Astra | 92.7 (2nd) | 8 / 40 | 24/24 | 9.1 s | $2.74 |
| **GPT-6.2 Sol** | 86.6 (7th) | 2 / 10 | **24/24** | 6.3 s | **$0.64** |
| GPT-6.1 Terra | 83.0 (9th) | 1 / 5 | 24/24 | 5.8 s | $0.30 |
| GPT-6 Luna | 63.5 (44th) | 0.10 / 0.50 | 24/24 | 3.4 s | $0.04 |

Each model ran at its lowest accepted reasoning effort (Astra and Sol "low", Terra and Luna
"none"). The case results come from `make eval-models`: the same golden set and deterministic
checks as `make eval`, one run per model, cost at list price (an upper bound: cached input is
billed lower). Full table: [eval-models.md](../eval-models.md). Sources:
<https://benchlm.ai/agentic>, and the dated copy in `evals/models.yaml`.

Sol was chosen first, before the measurements: within the top ten for agentic work at a quarter of
Astra's price. The measurements do not separate the four models: every one passes all 24 cases
once the tools do the analysis, so the choice rests on cost, latency and headroom, not on these
cases. Sol stays the default as the middle ground: Astra costs four times more and is slower
with no measured gain, while Terra and Luna are cheaper and faster but have less margin for
questions harder than the golden set. Luna, at a sixteenth of Sol's cost, is the first candidate
to switch to, after a held-out set and repeat runs show it holds up.

## Decision

OpenAI Responses API with an own agent loop, a step limit, streaming events and a per-turn trace.
Model set by `OPENAI_MODEL`; `gpt-6.2-sol` by default in the docs, reasoning effort low.

## Consequences

- The whole flow is in one module that a reviewer can read top to bottom.
- Switching provider means writing one adapter, not rewriting the agent.
- Tracing and evaluation are our own (ADR 0008), not a vendor dashboard.

## What would change it

Long-running or multi-agent flows that need checkpoints and resumption (then LangGraph or an
orchestrator), or a client already standardised on a framework.
