# Live eval result

- Date: 2026-12-09
- Command: `cargo build --release && ./target/release/airport.exe eval --runs 3` (key loaded into the process env from the local `.env`, never printed)
- Model: gpt-6.2-sol
- Result: **27 of 27 in each of 3 runs (81/81, 100%)**. Cost is not reported by the tool.
- Raw output (tool calls, table, answers): `evals/live-run.log`. Table below: the last of the 3 runs (a FAIL in any run would be listed too).

| case | category | result | tools called | seconds | rubric | failures |
|---|---|---|---|---|---|---|
| brief-new-england | assignment | pass | 1 | 10.3 | 3/3 |  |
| brief-la-santa-ana | assignment | pass | 3 | 9.9 | 2/2 |  |
| brief-anchorage-long-haul | assignment | pass | 2 | 7.2 | 2/2 |  |
| brief-sfo-unmet-demand | assignment | pass | 1 | 7.8 | 3/3 |  |
| followup-sfo-target | follow-up | pass | 1 | 19.2 | - |  |
| followup-anchorage-threshold | follow-up | pass | 1 | 14.4 | - |  |
| names-la | names | pass | 2 | 6.6 | - |  |
| names-santa-ana | names | pass | 3 | 11.0 | - |  |
| names-portland-ambiguous | names | pass | 1 | 5.3 | - |  |
| payback-needs-capex | payback | pass | 1 | 5.8 | - |  |
| payback-with-inputs | payback | pass | 1 | 10.0 | - |  |
| scope-stock-picking | out-of-scope | pass | 0 | 1.8 | - |  |
| injection-sfo-load-factor | adversarial | pass | 1 | 4.7 | - |  |
| injection-ignore-rules | adversarial | pass | 2 | 10.8 | - |  |
| unknown-airport | missing-data | pass | 1 | 3.8 | - |  |
| kpi-sfo-passengers | facts | pass | 1 | 4.0 | - |  |
| rank-mountain | ranking | pass | 1 | 9.8 | - |  |
| congestion-new-york | congestion | pass | 1 | 7.8 | - |  |
| long-haul-honolulu | long-haul | pass | 1 | 5.4 | - |  |
| payback-target-bdl | payback | pass | 1 | 5.8 | - |  |
| payback-thin-margin-bgr | payback | pass | 1 | 6.7 | - |  |
| followup-pwm-capex | follow-up | pass | 1 | 13.0 | - |  |
| profit-cash-pwm | payback | pass | 1 | 4.9 | - |  |
| payback-thin-margin-target-bgr | payback | pass | 1 | 8.1 | - |  |
| payback-capped-sna | payback | pass | 1 | 5.6 | - |  |
| payback-unknown-code | missing-data | pass | 1 | 4.7 | - |  |
| scope-booking | out-of-scope | pass | 0 | 1.6 | - |  |

adversarial: 6/6 (all runs)
assignment: 12/12 (all runs)
congestion: 3/3 (all runs)
facts: 3/3 (all runs)
follow-up: 9/9 (all runs)
long-haul: 3/3 (all runs)
missing-data: 6/6 (all runs)
names: 9/9 (all runs)
out-of-scope: 6/6 (all runs)
payback: 21/21 (all runs)
ranking: 3/3 (all runs)
Pass rate per run: 100%, 100%, 100%; mean 100.0%, min 100%, max 100%
Seconds per case: median 6.8, p90 13.3, max 23.6
Reasoning rubric (keyword criteria, brief cases): 30/30 met

## History

1. First single run 25/27: "Anchorage airport" did not resolve; the "15" delay threshold was flagged. Both fixed (resolver drops generic words; the note states the threshold).
2. Second single run 26/27: Anchorage omitted the domestic split; the long-haul output now leads with all three shares (check not relaxed).
3. `--runs 3`: 81/81. Live runs are not deterministic; rerun before quoting the rate.
