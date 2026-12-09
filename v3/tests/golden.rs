//! Golden outputs: `tests/fixtures/frozen_outputs.json` holds the committed expected results for
//! the brief's questions (scores, ranks, statuses, congestion, deficit, paybacks), and the list
//! below holds the lines `brief` must print. Regenerate only for an intended method change.
use std::sync::OnceLock;

use airport_v3::model::Ctx;
use airport_v3::{brief, congestion, geography, long_haul, payback, scoring, unmet};
use serde_json::{Value, json};

fn ctx() -> &'static Ctx {
    static CTX: OnceLock<Ctx> = OnceLock::new();
    CTX.get_or_init(|| Ctx::load(Some(concat!(env!("CARGO_MANIFEST_DIR"), "/../data").into())).expect("snapshot loads"))
}

fn golden() -> &'static Value {
    static GOLDEN: OnceLock<Value> = OnceLock::new();
    GOLDEN.get_or_init(|| {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../tests/fixtures/frozen_outputs.json");
        serde_json::from_str(&std::fs::read_to_string(path).expect("fixture")).expect("json")
    })
}

#[test]
fn new_england_ranking_matches_golden() {
    let states = geography::region_states("new-england").expect("region");
    let ranking = scoring::rank_airports(ctx(), &geography::airports_in_states(ctx(), &states));
    let scores: Vec<Value> = ranking
        .scores
        .iter()
        .map(|s| {
            json!({
                "airport": s.airport, "rank": s.rank, "score": s.score,
                "components": s.components, "feasibility_status": s.feasibility_status,
            })
        })
        .collect();
    let expected = golden()["ranking"].as_array().expect("ranking");
    assert_eq!(scores.len(), expected.len());
    for (got, want) in scores.iter().zip(expected) {
        assert_eq!(got, want, "ranking entry {}", want["airport"]);
    }
    assert_eq!(json!(ranking.terminal_fit_order), golden()["terminal_fit_order"]);
    assert_eq!(json!(ranking.near_tie), golden()["near_tie"]);
}

#[test]
fn la_vs_santa_ana_congestion_matches_golden() {
    let c = congestion::compare_congestion(ctx(), &["LAX".to_string(), "SNA".to_string()]);
    let got: serde_json::Map<String, Value> = c.airports.iter().map(|a| (a.airport.clone(), json!(a.index))).collect();
    assert_eq!(Value::Object(got), golden()["congestion"]);
}

#[test]
fn sfo_headroom_deficit_matches_golden() {
    let u = unmet::unmet_demand(ctx(), "SFO", 0.85).expect("SFO");
    let got = json!({
        "seat_shortfall_t12m": u.seat_shortfall_t12m,
        "months_above_target": u.months_above_target,
        "target_sensitivity": u.target_sensitivity,
    });
    assert_eq!(got, golden()["sfo"]);
    assert_eq!(u.extra_departures_t12m, Some(396));
    assert_eq!(u.months_covered, 12);
}

#[test]
fn payback_matches_golden() {
    let inputs = [("PWM", 2e8, 3e5), ("BOS", 5e8, 5e5), ("SNA", 5e8, 5e5), ("DAL", 5e8, 5e5), ("BGR", 1e8, 5e4)];
    for (code, capex, added) in inputs {
        let p = payback::payback_screen(ctx(), code, Some(capex), Some(added), None).expect(code);
        let got = json!({
            "payback_years": p.payback_years,
            "payback_years_range": p.payback_years_range,
            "annual_operating_cash_usd": p.annual_operating_cash_usd,
            "needs": p.needs,
            "capped": p.not_computed_because.is_some(),
        });
        assert_eq!(got, golden()["payback"][code], "payback {code}");
    }
}

#[test]
fn payback_inverse_and_missing_inputs() {
    // BOS, $200M capex, 20-year target: the traffic the project needs, not a payback.
    let p = payback::payback_screen(ctx(), "BOS", Some(2e8), None, Some(20.0)).expect("BOS");
    let need = p.required_added_annual_enplanements.expect("required");
    let (low, high) = p.required_range.expect("range");
    assert!(low < need && need < high);
    assert!(p.needs.is_empty() && p.payback_years.is_none());
    // The requirement, fed back in, pays back in the target period.
    let back = payback::payback_screen(ctx(), "BOS", Some(2e8), Some(need as f64), None).expect("BOS");
    assert_eq!(back.payback_years, Some(20.0));
    // Nothing given: both investor inputs are asked for, no figure is invented.
    let bare = payback::payback_screen(ctx(), "PWM", None, None, None).expect("PWM");
    assert_eq!(bare.needs.len(), 2);
    assert!(bare.payback_years.is_none() && bare.annual_operating_cash_usd.is_none());
    // A sourced cap also stops the inverse.
    let capped = payback::payback_screen(ctx(), "SNA", Some(5e8), None, Some(20.0)).expect("SNA");
    assert!(capped.not_computed_because.is_some() && capped.required_added_annual_enplanements.is_none());
}

#[test]
fn anc_long_haul_counts_and_shares() {
    let l = long_haul::long_haul_share(ctx(), "ANC", 3000).expect("ANC");
    assert_eq!((l.domestic_long_haul_flights, l.domestic_flights), (990, 20_199));
    assert_eq!(l.method, "direct (T-100 segments)");
    let counts: Vec<(i64, i64)> = l.populations.iter().map(|p| (p.long_haul_departures, p.departures)).collect();
    assert_eq!(counts, [(25_608, 87_705), (1_081, 40_214), (24_527, 47_491), (13_201, 75_138), (12_407, 12_567)]);
    let pct = |v: Option<f64>| format!("{:.1}", v.expect("share") * 100.0);
    assert_eq!(pct(l.all_departures_share), "29.2");
    assert_eq!(pct(l.domestic_long_haul_share), "4.9");
    assert_eq!(pct(l.combined_estimate_share), "18.5");
    let alt = &l.by_definition[1];
    assert_eq!(alt.threshold_mi, 2485);
    assert_eq!(pct(alt.all_departures_share), "41.1");
    assert_eq!(long_haul::long_haul_share(ctx(), "ANC", 2485).expect("ANC").by_definition.len(), 2);
    assert!(long_haul::long_haul_share(ctx(), "ZZZ", 3000).is_none());
}

/// The headline lines of the four answers, as `airport brief` must print them.
#[test]
fn brief_prints_the_golden_figures() {
    let text = brief::brief(ctx()).expect("brief");
    let expected = [
        "=== Which airports in New England are strong candidates for terminal expansion?",
        "=== Compare LA and Santa Ana airport congestion levels.",
        "=== What is the percentage of long haul flights out of Anchorage airport?",
        "=== What is the unmet flight demand in SFO airport and why?",
        // 1. ranking: terminal-fit shortlist, scores and statuses
        "PWM  investigate_terminal_expansion (demand score 63.6",
        "BDL  investigate_terminal_expansion (demand score 56.1",
        "BTV  investigate_terminal_expansion (demand score 54.5",
        "BOS  potential_airfield_constraint (demand score 64.0",
        "HVN  insufficient_evidence (demand score 44.5",
        "BGR  weak_demand_signal (demand score 65.7",
        "ACK  weak_demand_signal (demand score 44.0",
        "PVD  weak_demand_signal (demand score 43.2",
        "ORH  weak_demand_signal (demand score 38.2",
        "MHT  weak_demand_signal (demand score 34.2",
        "Near tie: BGR, BOS, PWM",
        // 2. congestion
        "index 66.4 / 100",
        "index 53.6 / 100",
        "passenger cap: The Settlement Agreement caps John Wayne Airport at 12.2 million",
        // 3. long haul
        "Long-haul departures from ANC (>= 3,000 mi; On-Time 2025-10 to 2026-09; T-100 2025-09 to 2026-08)",
        "  Domestic, reporting carriers: 990 of 20,199 flights = 4.9%",
        "  All carriers incl. cargo (T-100): 87,705 departures, 12,567 international averaging 4,346 mi",
        "  All departures: 29.2%, direct (T-100 segments); the fallback estimate would give 18.5%",
        "    all departures: 25,608 of 87,705 = 29.2%",
        "    passenger service (classes F, L): 1,081 of 40,214 = 2.7%",
        "    cargo service (classes G, P): 24,527 of 47,491 = 51.6%",
        "    domestic: 13,201 of 75,138 = 17.6%",
        "    international: 12,407 of 12,567 = 98.7%",
        "    >= 3,000 mi: 4.9% of domestic passenger flights, 2.7% of passenger-service departures, 29.2% of all departures incl. cargo",
        "    >= 2,485 mi (4,000 km): 17.8% of domestic passenger flights, 9.5% of passenger-service departures, 41.1% of all departures incl. cargo",
        "  Route data: T-100 Segment (All Carriers), 2025-09 to 2026-08 (12 of 12 months;",
        "  Passengers per departure: 31.9",
        "  Longest domestic routes: ATL 3,417 mi (159), JFK 3,386 mi (71), BOS 3,383 mi (10), EWR 3,370 mi (112), IAD 3,356 mi (119)",
        "Caveat: Route-level minus airport-level T-100 departures: all departures +0; domestic +0; international +0.",
        // 4. unmet demand
        "Capacity pressure (unmet-demand proxy) at SFO San Francisco International Airport (T-100 2025-09 to 2026-08; On-Time 2025-10 to 2026-09)",
        "  T12M load factor 81.7% vs target 85%; 1 of 12 months above target",
        "    load_factor            0.817  percentile  87%  planes fuller than at most US airports",
        "    fare_premium           0.093  percentile  87%  fares well above the distance norm",
        "    taxi_out_min          23.632  percentile  97%  long taxi-out times",
        "    delayed_15_share       0.262  percentile  85%  frequent delays",
        "    growth_yoy             0.003  percentile  48%  within the normal range",
        "    sourced limit: schedule facilitated: FAA designates SFO an IATA Level 2 airport",
        "    gates: 101 gates (contact basis: Operational contact gates,",
        "262,359 T12M passengers per gate. Limitations: Operational gates only",
        "  Capacity headroom deficit: 67,382 seats = about 396 equivalent departures at 170 seats each",
        "    target 80%: 850,127 seats (about 4,997 departures), above it in 9 of 12 months",
        "    target 85%: 67,382 seats (about 396 departures), above it in 1 of 12 months",
        "    target 90%: 0 seats (about 0 departures), above it in 0 of 12 months",
        "Assumption: A load factor of 85% is an assumed target",
    ];
    let missing: Vec<&str> = expected.iter().copied().filter(|line| !text.contains(line)).collect();
    assert!(missing.is_empty(), "golden figures missing from the brief:\n{}", missing.join("\n"));
    // The committed sample answer is exactly what `brief` prints (regenerate it with the fixture).
    let committed = include_str!("../evals/brief.txt").replace("\r\n", "\n");
    assert_eq!(text.replace("\r\n", "\n").trim_end(), committed.trim_end(), "evals/brief.txt is stale");
}
