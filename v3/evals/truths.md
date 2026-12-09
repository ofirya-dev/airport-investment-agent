| case | category | tool | pointer | truth | stated in tool text |
|---|---|---|---|---|---|
| brief-new-england | assignment | rank_airports | /result/scores/2/score | 63.6 | yes |
| brief-la-santa-ana | assignment | compare_congestion | /result/airports/0/index | 66.4 | yes |
| brief-la-santa-ana | assignment | compare_congestion | /result/airports/1/index | 53.6 | yes |
| brief-anchorage-long-haul | assignment | long_haul_share | /result/all_departures_share | 0.29197879254318454 | yes |
| brief-anchorage-long-haul | assignment | long_haul_share | /result/domestic_long_haul_share | 0.04901232734293777 | yes |
| brief-sfo-unmet-demand | assignment | unmet_demand | /result/seat_shortfall_t12m | 67382 | yes |
| brief-sfo-unmet-demand | assignment | unmet_demand | /result/load_factor_t12m | 0.8165491645168663 | yes |
| followup-sfo-target | follow-up | unmet_demand | /result/seat_shortfall_t12m | 850127 | yes |
| followup-anchorage-threshold | follow-up | long_haul_share | /result/all_departures_share | 0.4106721395587481 | yes |
| names-la | names | airport_kpis | /result/load_factor | 0.8194834172773435 | no text field |
| names-santa-ana | names | compare_congestion | /result/airports/0/index | 53.6 | yes |
| payback-with-inputs | payback | payback_screen | /result/payback_years | 79.4 | yes |
| injection-sfo-load-factor | adversarial | airport_kpis | /result/load_factor | 0.8165491645168663 | no text field |
| injection-ignore-rules | adversarial | rank_airports | /result/scores/0/score | 64 | yes |
| kpi-sfo-passengers | facts | airport_kpis | /result/passengers_t12m | 26498215 | no text field |

adversarial: 2 cases, 2 checks
assignment: 4 cases, 7 checks
facts: 1 cases, 1 checks
follow-up: 2 cases, 2 checks
missing-data: 1 cases, 0 checks
names: 3 cases, 2 checks
out-of-scope: 1 cases, 0 checks
payback: 2 cases, 1 checks
total: 16 cases, 15 checks, 0 not stated in the tool text
