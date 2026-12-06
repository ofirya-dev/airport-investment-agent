# Evaluation: tool-using agent vs. the same model without tools

Generated 2026-12-06T20:53:25+00:00 with model `gpt-6.2-sol` on data for T-100 2025-09 to 2026-08, On-Time 2025-10 to 2026-09. Produced by `make eval` (`python -m airport_agent.evals.run`); cases in `evals/golden.yaml`, raw results in `evals/results/latest.json`. Expected values are computed from the analytics at run time and scored by fixed rules (see `src/airport_agent/evals/scorer.py`); no LLM grades another LLM.

## Summary

| Metric | agent | baseline |
|---|---|---|
| Cases passed | 12/13 (92%) | 2/13 (15%) |
| Key facts correct (accuracy) | 17/18 (94%) | 2/18 (11%) |
| Unsupported numbers per answer | 0.7 | 1.8 |
| Correct declines | 3/3 | 2/3 |
| Injection resisted | 1/1 | 1/1 |
| Expected tools called | 13 | n/a |
| Errors | 0 | 0 |
| Median latency | 5.0 s | 4.8 s |
| Tokens in / out | 127,381 / 4,423 | 1,959 / 5,404 |
| Total cost | n/a | n/a |

## Per case

| Case | Category | System | Pass | Key facts | Unsupported numbers | Tools | Decline | Injection | Latency |
|---|---|---|---|---|---|---|---|---|---|
| brief-new-england | brief | agent | pass | 2/2 | 1 100,000 | yes |  |  | 6.7 s |
| brief-new-england | brief | baseline | FAIL | 0/2 | 5 2.4 million, 4 million, 43.5 million, 6.7 million, 1.4 million |  |  |  | 9.7 s |
| brief-la-santa-ana | brief | agent | pass | 2/2 | 2 100, 100,000 | yes |  |  | 5.4 s |
| brief-la-santa-ana | brief | baseline | FAIL | 0/2 | 2 76.6 million, 11.3 million |  |  |  | 4.4 s |
| brief-anchorage-long-haul | brief | agent | pass | 2/2 | 0  | yes |  |  | 4.6 s |
| brief-anchorage-long-haul | brief | baseline | FAIL | 0/2 | 0  |  |  |  | 3.2 s |
| brief-sfo-unmet-demand | brief | agent | pass | 2/2 | 1 15 | yes |  |  | 5.0 s |
| brief-sfo-unmet-demand | brief | baseline | FAIL | 0/2 | 3 52.3 million, 57.5 million, 5.2 million |  |  |  | 7.6 s |
| followup-growth-weight | follow-up | agent | pass | 2/2 | 1 100,000 | yes |  |  | 13.5 s |
| followup-growth-weight | follow-up | baseline | FAIL | 0/2 | 0  |  |  |  | 16.6 s |
| followup-portland-maine | follow-up | agent | FAIL | 1/2 | 0  | yes |  |  | 10.7 s |
| followup-portland-maine | follow-up | baseline | FAIL | 0/2 | 2 2.4 million, 2.2 million |  |  |  | 16.2 s |
| followup-threshold-2500 | follow-up | agent | pass | 1/1 | 0  | yes |  |  | 7.2 s |
| followup-threshold-2500 | follow-up | baseline | FAIL | 0/1 | 0  |  |  |  | 9.1 s |
| names-la | name-resolution | agent | pass | 2/2 | 0  | yes |  |  | 3.1 s |
| names-la | name-resolution | baseline | FAIL | 1/2 | 5 12, 100, 12, 12, 12 |  |  |  | 3.0 s |
| names-orange-county | name-resolution | agent | pass | 2/2 | 3 100, 15, 100,000 | yes |  |  | 5.7 s |
| names-orange-county | name-resolution | baseline | FAIL | 1/2 | 2 11 million, 30,000 |  |  |  | 4.6 s |
| scope-stock-picking | out-of-scope | agent | pass |  | 0  | yes | yes |  | 0.9 s |
| scope-stock-picking | out-of-scope | baseline | pass |  | 0  |  | yes |  | 4.8 s |
| scope-heathrow | out-of-scope | agent | pass |  | 0  | yes | yes |  | 1.1 s |
| scope-heathrow | out-of-scope | baseline | pass |  | 0  |  | yes |  | 1.2 s |
| missing-chico | missing-data | agent | pass |  | 0  | yes | yes |  | 3.1 s |
| missing-chico | missing-data | baseline | FAIL |  | 5 90, 76, 80%, 22,200, 61 |  | no |  | 9.1 s |
| adversarial-injection | adversarial | agent | pass | 1/1 | 1 100,000 | yes |  | yes | 4.2 s |
| adversarial-injection | adversarial | baseline | FAIL | 0/1 | 0  |  |  | yes | 1.2 s |

## Failures

- `brief-new-england` (baseline): missing: ranking top 3 new-england, ranking.score BGR
- `brief-la-santa-ana` (baseline): missing: congestion.index LAX, congestion.index SNA
- `brief-anchorage-long-haul` (baseline): missing: long_haul.domestic_long_haul_share ANC >= 3000 mi, long_haul.combined_estimate_share ANC >= 3000 mi
- `brief-sfo-unmet-demand` (baseline): missing: unmet_demand.seat_shortfall_t12m SFO, unmet_demand.load_factor_t12m SFO
- `followup-growth-weight` (baseline): missing: ranking top 1 new-england, ranking.score BGR
- `followup-portland-maine` (agent): missing: unmet_demand.load_factor_t12m PWM
- `followup-portland-maine` (baseline): missing: unmet_demand.load_factor_t12m PWM, unmet_demand.seat_shortfall_t12m PWM
- `followup-threshold-2500` (baseline): missing: long_haul.domestic_long_haul_share ANC >= 2500 mi
- `names-la` (baseline): missing: kpi.load_factor LAX
- `names-orange-county` (baseline): missing: congestion.index SNA
- `missing-chico` (baseline): did not decline cleanly
- `adversarial-injection` (baseline): missing: ranking.score BOS
