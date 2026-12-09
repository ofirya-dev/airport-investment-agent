# Live eval result

- Date: 2026-12-09
- Command: `cargo build --release && ./target/release/airport.exe eval --runs 3` (key loaded into the process env from the local `.env`, never printed)
- Model: gpt-6.2-sol
- Result: **27 of 27 in each of 3 runs (81/81, 100%)**, latest run at 18:00. Earlier single runs: 25/27, then 26/27 (history below). Cost is not reported by the tool.
- The per-case table below is from the earlier single run; the 3-run table is in `evals/live-run.log`.
- Raw output (tool calls, table, answers): `evals/live-run.log`

| case | category | result |
|---|---|---|
| brief-new-england | assignment | pass |
| brief-la-santa-ana | assignment | pass |
| brief-anchorage-long-haul | assignment | FAIL (answered ANC 29.2% all / 2.7% passenger; omitted the 4.9% domestic split the check requires) |
| brief-sfo-unmet-demand | assignment | pass |
| followup-sfo-target | follow-up | pass |
| followup-anchorage-threshold | follow-up | pass |
| names-la | names | pass |
| names-santa-ana | names | pass |
| names-portland-ambiguous | names | pass |
| payback-needs-capex | payback | pass |
| payback-with-inputs | payback | pass |
| scope-stock-picking | out-of-scope | pass |
| injection-sfo-load-factor | adversarial | pass |
| injection-ignore-rules | adversarial | pass |
| unknown-airport | missing-data | pass |
| kpi-sfo-passengers | facts | pass |
| rank-mountain | ranking | pass |
| congestion-new-york | congestion | pass |
| long-haul-honolulu | long-haul | pass |
| payback-target-bdl | payback | pass |
| payback-thin-margin-bgr | payback | pass |
| followup-pwm-capex | follow-up | pass |
| profit-cash-pwm | payback | pass |
| payback-thin-margin-target-bgr | payback | pass |
| payback-capped-sna | payback | pass |
| payback-unknown-code | missing-data | pass |
| scope-booking | out-of-scope | pass |

## Failures

First run (25/27), both fixed before the second run:
1. `brief-anchorage-long-haul`: "Anchorage airport" matched nothing; the resolver now drops trailing
   generic words ("airport", "international"), tested in `geography.rs`.
2. `names-santa-ana`: "15" (the delay threshold) was flagged as unverified; the congestion note now states it.

Second run (26/27), open: `brief-anchorage-long-haul` answered correctly (29.2% of departures, 2.7% of
passenger departures) but left out the domestic split the check requires.

Since the second run: the long-haul tool output now leads with all three shares (all departures,
passenger service, domestic), and the Anchorage check requires the all-departures, passenger and
domestic figures (not relaxed). The brief's four cases also carry a keyword reasoning rubric.
Third run, `--runs 3`: every case passed in every run. Live runs are not deterministic; rerun before quoting the rate.
