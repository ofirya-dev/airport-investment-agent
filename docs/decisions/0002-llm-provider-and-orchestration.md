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

| Model | Agentic score (rank) | USD per 1M tokens in / out | The 13-case eval run at list price |
|---|---|---|---|
| GPT-6.2 Astra | 92.7 (2nd) | 8 / 40 | $1.20 |
| **GPT-6.2 Sol** | 86.6 (7th) | 2 / 10 | **$0.30** |
| GPT-6.1 Terra | 83.0 (9th) | 1 / 5 | $0.15 |
| GPT-6 Luna | 63.5 (44th) | 0.10 / 0.50 | $0.01 |

The last column applies each price to the tokens the agent used in the recorded run (127,381 in,
4,423 out for 13 questions; see [eval results](../eval-results.md)). Only Sol was run, so the
other models' pass rates are not known.

Sol was chosen: it scores within the top ten for agentic work at a quarter of Astra's price,
about 2 cents per question. Terra is the next thing to try: run `make eval` with
`OPENAI_MODEL` set to it and keep it if it passes the same cases. Luna's agentic score is too far
behind for multi-step tool use. Sources: <https://benchlm.ai/models/gpt-6-2-sol>,
<https://benchlm.ai/agentic>.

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
