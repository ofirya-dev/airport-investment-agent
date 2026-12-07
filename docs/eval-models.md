# Evaluation by model: public benchmark beside our own cases

Generated 2026-12-07T00:31:33+00:00 on data for T-100 2025-09 to 2026-08, On-Time 2025-10 to 2026-09. Produced by `make eval-models` (`python -m airport_agent.evals.models`): the same 13 cases and deterministic checks as [eval-results.md](eval-results.md), agent only. Benchmark columns are BenchLM's agentic surface as of 2026-12-06 (https://benchlm.ai/agentic); cost is the run's tokens at list price, an upper bound because cached input is billed lower. One run per model: a difference of one case is within run-to-run variation.

| Model | BenchLM agentic (rank) | USD per 1M in / out | Cases passed | Key facts | Unsupported numbers per answer | Median latency | Cost of the run |
|---|---|---|---|---|---|---|---|
| [GPT-6.2 Astra](https://benchlm.ai/models/gpt-6-2-astra) (`gpt-6.2-astra`) | 92.7 (2) | 8 / 40 | 13/13 | 18/18 | 0.7 | 8.8 s | $1.30 |
| [GPT-6.2 Sol](https://benchlm.ai/models/gpt-6-2-sol) (`gpt-6.2-sol`) | 86.6 (7) | 2 / 10 | 13/13 | 18/18 | 0.7 | 5.6 s | $0.32 |
| [GPT-6.1 Terra](https://benchlm.ai/models/gpt-6-1-terra) (`gpt-6.1-terra`) | 83 (9) | 1 / 5 | 13/13 | 18/18 | 0.6 | 6.0 s | $0.15 |
| [GPT-6 Luna](https://benchlm.ai/models/gpt-6-luna) (`gpt-6-luna`) | 63.5 (44) | 0.1 / 0.5 | 12/13 | 18/18 | 0.5 | 3.9 s | $0.02 |

## Failed cases

- `gpt-6-luna`: missing-chico
