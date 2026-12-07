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

| Model | Agentic score (rank) | USD per 1M tokens in / out | Our 13 cases (2026-12-07) | Cost of that run |
|---|---|---|---|---|
| GPT-6.2 Astra | 92.7 (2nd) | 8 / 40 | 13/13 | $1.30 |
| **GPT-6.2 Sol** | 86.6 (7th) | 2 / 10 | **13/13** | **$0.32** |
| GPT-6.1 Terra | 83.0 (9th) | 1 / 5 | 13/13 | $0.15 |
| GPT-6 Luna | 63.5 (44th) | 0.10 / 0.50 | 12/13 | $0.02 |

The case results come from `make eval-models`: the same golden set and deterministic checks as
`make eval`, one run per model, cost at list price (an upper bound: cached input is billed lower).
Full table: [eval-models.md](../eval-models.md). Sources: <https://benchlm.ai/agentic>, and the
dated copy in `evals/models.yaml`.

Sol was chosen first: within the top ten for agentic work at a quarter of Astra's price, about 2
cents per question. The measured run agrees with the public ranking at the ends: Astra and the
two mid-priced models pass everything, and Luna, the one far down the agentic ranking, fails the
case that matters most for trust (it answered about an airport with no data instead of
declining). Terra passed every case at half Sol's cost, with similar latency. One run per model
cannot separate Sol from Terra; switching the demo to Terra is a reasonable saving after repeat
runs confirm it. Astra adds cost and latency (8.8 s median) without a measured gain here.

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
