# The agent against generic models

Generated 2026-12-07T01:54:32+00:00 on data for T-100 2025-09 to 2026-08, On-Time 2025-10 to 2026-09. Produced by `make eval-models` (`python -m airport_agent.evals.models`): the same 6 cases and deterministic checks as [eval-results.md](eval-results.md). *Agent* rows run our agent on that model; *generic* rows send the same questions to the model alone, with a neutral analyst prompt and no tools; *research* rows give that model OpenAI's hosted web search and code interpreter (at most 3 tool calls per answer), and a figure it found on the web counts as unsupported unless it matches our data. Generic and research rows stop at a per-row budget, shown where it was reached. Benchmark columns are BenchLM's agentic surface as of 2026-12-06 (https://benchlm.ai/agentic); cost is the run's tokens at the list price of the route the row ran on (OpenAI's API, or Bedrock on-demand in the row's region), an upper bound because cached input is billed lower; research rows add hosted-tool fees. One run per row: a difference of one case is within run-to-run variation.

| Model | System | Reasoning effort | BenchLM agentic (rank) | USD per 1M in / out | Cases passed | Key facts | Unsupported numbers per answer | Correct declines | Median latency | Cost of the run |
|---|---|---|---|---|---|---|---|---|---|---|
| [GPT-6.2 Sol](https://benchlm.ai/models/gpt-6-2-sol) (`gpt-6.2-sol`) | Generic + web search + code | low | 86.6 (7) | 2 / 10 | 1/6 | 2/12 | 5.8 | n/a | 6.2 s | $0.23 (8 searches, 0 code sessions) |
| [GPT-6.1 Terra](https://benchlm.ai/models/gpt-6-1-terra) (`gpt-6.1-terra`) | Generic + web search + code | none | 83 (9) | 1 / 5 | 1/6 | 3/12 | 4.3 | n/a | 12.5 s | $0.28 (13 searches, 0 code sessions) |
| [GPT-6 Luna](https://benchlm.ai/models/gpt-6-luna) (`gpt-6-luna`) | Generic + web search + code | none | 63.5 (44) | 0.1 / 0.5 | 1/6 | 2/12 | 5.2 | n/a | 11.9 s | $0.24 (22 searches, 0 code sessions) |
| [Claude Fable 5.2](https://benchlm.ai/models/claude-fable-5-2) (`us.anthropic.claude-fable-5-2`) | not run: Bedrock Marketplace agreement for Anthropic models not yet accepted | | 92.8 (1) | 8 / 40 | | | | | | |
| [Claude Opus 5.5](https://benchlm.ai/models/claude-opus-5-5) (`us.anthropic.claude-opus-5-5`) | not run: Bedrock Marketplace agreement for Anthropic models not yet accepted | | 87 (6) | 4 / 20 | | | | | | |
| [Gemini 4 Neon](https://benchlm.ai/models/gemini-4-neon) (`gemini-4-neon`) | not run: needs a Google AI API key (a new supplier) | | 92.3 (3) | 3 / 15 | | | | | | |

## Failed cases

- `gpt-6.2-sol` (research): brief-new-england, brief-la-santa-ana, brief-anchorage-long-haul, brief-sfo-unmet-demand, false-premise-sfo
- `gpt-6.1-terra` (research): brief-new-england, brief-la-santa-ana, brief-anchorage-long-haul, brief-sfo-unmet-demand, false-premise-sfo
- `gpt-6-luna` (research): brief-new-england, brief-la-santa-ana, brief-anchorage-long-haul, brief-sfo-unmet-demand, false-premise-sfo
