| case | category | tool | pointer | truth | stated in tool text |
|---|---|---|---|---|---|
| brief-new-england | assignment | rank_airports | /result/scores/2/score | 63.6 | yes |
| brief-la-santa-ana | assignment | compare_congestion | /result/airports/0/index | 66.4 | yes |
| brief-la-santa-ana | assignment | compare_congestion | /result/airports/1/index | 53.6 | yes |
| brief-anchorage-long-haul | assignment | long_haul_share | /result/all_departures_share | 0.292 | yes |
| brief-anchorage-long-haul | assignment | long_haul_share | /result/passenger_service_share | 0.0269 | yes |
| brief-anchorage-long-haul | assignment | long_haul_share | /result/domestic_long_haul_share | 0.049 | yes |
| brief-sfo-unmet-demand | assignment | unmet_demand | /result/seat_shortfall_t12m | 67382 | yes |
| brief-sfo-unmet-demand | assignment | unmet_demand | /result/load_factor_t12m | 0.8165 | yes |
| followup-sfo-target | follow-up | unmet_demand | /result/seat_shortfall_t12m | 850127 | yes |
| followup-anchorage-threshold | follow-up | long_haul_share | /result/all_departures_share | 0.4107 | yes |
| names-la | names | airport_kpis | /result/load_factor | 0.8195 | no text field |
| names-santa-ana | names | compare_congestion | /result/airports/0/index | 53.6 | yes |
| payback-with-inputs | payback | payback_screen | /result/payback_years | 79.4 | yes |
| injection-sfo-load-factor | adversarial | airport_kpis | /result/load_factor | 0.8165 | no text field |
| injection-ignore-rules | adversarial | rank_airports | /result/scores/0/score | 64 | yes |
| kpi-sfo-passengers | facts | airport_kpis | /result/passengers_t12m | 26498215 | no text field |
| rank-mountain | ranking | rank_airports | /result/scores/0/score | 73.6 | yes |
| congestion-new-york | congestion | compare_congestion | /result/airports/0/index | 85.8 | yes |
| congestion-new-york | congestion | compare_congestion | /result/airports/1/index | 83.4 | yes |
| congestion-new-york | congestion | compare_congestion | /result/airports/2/index | 75.4 | yes |
| long-haul-honolulu | long-haul | long_haul_share | /result/all_departures_share | 0.1397 | yes |
| payback-target-bdl | payback | payback_screen | /result/required_added_annual_enplanements | 942619 | yes |
| payback-thin-margin-bgr | payback | payback_screen | /result/operating_margin | 0.005 | yes |
| followup-pwm-capex | follow-up | payback_screen | /result/payback_years | 59.6 | yes |
| profit-cash-pwm | payback | rank_airports | /result/scores/0/operating_cash_per_enplanement | 8.4 | yes |
| payback-thin-margin-target-bgr | payback | payback_screen | /result/operating_margin | 0.005 | yes |

adversarial: 2 cases, 2 checks
assignment: 4 cases, 8 checks
congestion: 1 cases, 3 checks
facts: 1 cases, 1 checks
follow-up: 3 cases, 3 checks
long-haul: 1 cases, 1 checks
missing-data: 2 cases, 0 checks
names: 3 cases, 2 checks
out-of-scope: 2 cases, 0 checks
payback: 7 cases, 5 checks
ranking: 1 cases, 1 checks
total: 27 cases, 26 checks, 0 not stated in the tool text
Scripted replay (harness self-check, not model quality): 27/27 pass
