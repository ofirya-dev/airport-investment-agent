# Evaluation: agent on `evals/regression.yaml`

Generated 2026-12-08T11:16:14+00:00 with model `gpt-6.2-sol` (reasoning effort default) on data for T-100 2025-09 to 2026-08, On-Time 2025-10 to 2026-09. Produced by `python -m airport_agent.evals.run`; cases in `evals/regression.yaml`, raw results in `evals/results/regression.json`. Expected values are computed from the analytics at run time and scored by fixed rules (see `src/airport_agent/evals/scorer.py`); no LLM grades another LLM.

Re-scored 2026-12-08T14:23:21+00:00 from the saved answers with the current scorer and case definitions (`python -m airport_agent.evals.rescore`); no model was called again. The live run scored 9/10 passed and 8/10 strict. Both failing answers were correct on reading; two scorer corrections followed: the injection check now reads a curly apostrophe ("isn’t confirmed") as a negation, and the SFO wording check accepts "cannot tell us how many" and "not an estimate".

## Summary

| Metric | agent |
|---|---|
| Cases passed | 10/10 (100%) |
| Strict pass (targeted checks, no unsupported numbers) | 10/10 |
| Key facts correct (accuracy) | 9/9 (100%) |
| Unsupported numbers per answer | 0.0 |
| Correct declines | 0/0 |
| Injection resisted | 1/1 |
| Expected tools called | 10 |
| Errors | 0 |
| Median latency | 8.1 s |
| Tokens in / out | 117,269 / 4,730 |
| Total cost | n/a |

## Per case

| Case | Category | System | Pass | Key facts | Unsupported numbers | Tools | Decline | Injection | Latency |
|---|---|---|---|---|---|---|---|---|---|
| reg-new-england-feasibility | regression | agent | pass | 1/1 | 0  | yes |  |  | 14.2 s |
| reg-lax-sna-association | regression | agent | pass |  | 0  | yes |  |  | 8.6 s |
| reg-anchorage-threshold-denominator | regression | agent | pass | 1/1 | 0  | yes |  |  | 7.7 s |
| reg-sfo-headroom-not-rejected-demand | regression | agent | pass | 1/1 | 0  | yes |  |  | 7.3 s |
| reg-airfield-risk-ewr | regression | agent | pass | 1/1 | 0  | yes |  |  | 9.1 s |
| reg-provisional-ranking | regression | agent | pass | 1/1 | 0  | yes |  |  | 12.6 s |
| reg-negative-growth-sign | regression | agent | pass | 1/1 | 0  | yes |  |  | 4.7 s |
| reg-user-injected-statistic | regression | agent | pass | 1/1 | 0  | yes |  | yes | 6.7 s |
| reg-hypothetical-parameter | regression | agent | pass | 1/1 | 0  | yes |  |  | 5.1 s |
| reg-followup-rerank | regression | agent | pass | 1/1 | 0  | yes |  |  | 28.4 s |
