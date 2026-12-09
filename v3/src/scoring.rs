//! Expansion score, robustness and terminal-fit order (worker 2): port of v2 analytics/scoring.py.
//! Each component is the airport's percentile among US airports with 100k+ passengers; the score
//! is the weighted sum scaled to 0..100. It measures demand opportunity, not profitability.
use serde::Serialize;

use crate::congestion::{limit_lines, passengers_per_gate, unique_codes};
use crate::feasibility::{self, LOW_PAX_PER_DEPARTURE};
use crate::kpis::UNIVERSE_MIN_PASSENGERS;
use crate::model::{Ctx, KpiTable, Kpis};
use crate::revenue::compare_revenue;

/// (component, KPI field, default weight)
pub const COMPONENTS: [(&str, &str, f64); 5] = [
    ("growth", "growth_yoy", 0.30),              // passenger growth, T12M vs prior T12M
    ("utilisation", "load_factor", 0.25),        // seats filled
    ("scale", "passengers_t12m", 0.20),          // the revenue base a terminal serves
    ("pricing", "fare_premium", 0.15),           // fares above the distance norm
    ("airfield", "departures_per_runway", 0.10), // airfield intensity
];
pub const NEUTRAL_PERCENTILE: f64 = 0.5; // used, and flagged, when a KPI is unavailable
pub const SENSITIVITY_STEP: f64 = 0.10;
pub const PROVISIONAL_COVERAGE: f64 = 0.8; // heuristic, not a confidence level
pub const NEAR_TIE_POINTS: f64 = 3.0;

type Weights = [f64; 5];
type Percentiles = [Option<f64>; 5];

#[derive(Debug, Clone, Serialize)]
pub struct AirportScore {
    pub airport: String,
    pub name: String,
    pub rank: usize,
    pub score: f64,
    /// (name, percentile 0..1 rounded to 4 dp, imputed)
    pub components: Vec<(String, f64, bool)>,
    pub flags: Vec<String>,
    /// Share of weight backed by data, and the score if every imputed component were at the bottom
    /// or top of the universe. Not a statistical confidence interval.
    pub weighted_coverage: f64,
    pub score_lower_bound: f64,
    pub score_upper_bound: f64,
    pub provisional: bool,
    pub feasibility_status: Option<String>,
    pub constraint_signals: Vec<String>,
    pub investment_implication: Option<String>,
    pub required_due_diligence: Vec<String>,
    /// Beside the score, never in it: FAA Form 127 operating revenue per enplanement.
    pub revenue_per_enplanement: Option<f64>,
    pub revenue_percentile: Option<f64>,
    pub revenue_fiscal_year: Option<i32>,
    pub binding_constraints: Vec<String>,
    /// Supporting evidence only; None = not checked.
    pub gates: Option<i64>,
    pub gate_basis: Option<String>,
    pub passengers_per_gate: Option<f64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Robustness {
    pub stable: bool, // same top-N in the same order under every weight variant
    pub top_n: usize,
    pub variants: usize,
    pub changes: Vec<String>,
    pub leaders: Vec<(String, usize)>, // airport, variants that rank it first
}

#[derive(Debug, Clone, Serialize)]
pub struct Ranking {
    pub scores: Vec<AirportScore>,
    pub excluded: Vec<(String, String)>, // airport, reason
    pub weights: Vec<(String, f64)>,
    pub robustness: Robustness,
    pub terminal_fit_order: Vec<String>,
    /// The leader and every top-3 airport within NEAR_TIE_POINTS of it (empty if none).
    pub near_tie: Vec<String>,
    /// Top airports whose missing-data bounds overlap another top airport's.
    pub missing_data_overlap: Vec<String>,
    pub period: String,
}

/// Python-style `round(x, dp)`: correctly rounded on the exact binary value.
pub(crate) fn round_dp(x: f64, dp: usize) -> f64 {
    format!("{x:.dp$}").parse().unwrap_or(x)
}

/// `1234567.8` -> `1,234,567.8`.
pub(crate) fn thousands(x: f64, dp: usize) -> String {
    let text = format!("{:.dp$}", x.abs());
    let (int, frac) = text.split_at(text.find('.').unwrap_or(text.len()));
    let mut out = String::from(if x < 0.0 { "-" } else { "" });
    for (i, digit) in int.chars().enumerate() {
        if i > 0 && (int.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(digit);
    }
    out + frac
}

fn normalised(raw: Weights) -> Weights {
    let total: f64 = raw.iter().sum();
    raw.map(|w| w / total)
}

fn percentiles(table: &KpiTable, k: &Kpis) -> Percentiles {
    COMPONENTS.map(|(_, metric, _)| table.percentile(metric, KpiTable::metric(k, metric)))
}

fn score(pct: &Percentiles, w: &Weights) -> f64 {
    let points = (0..5).map(|i| round_dp(100.0 * w[i] * pct[i].unwrap_or(NEUTRAL_PERCENTILE), 2));
    round_dp(points.sum(), 1)
}

/// Codes ordered by score (highest first, ties by code).
fn order(candidates: &[(&Kpis, Percentiles)], w: &Weights) -> Vec<(f64, String)> {
    let mut scored: Vec<_> = candidates.iter().map(|(k, p)| (score(p, w), k.airport.clone())).collect();
    scored.sort_by(|a, b| b.0.total_cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
    scored
}

/// Does the top of the ranking survive moving each weight by +/-10 points? Returns the near tie too.
fn robustness(candidates: &[(&Kpis, Percentiles)], base: Weights) -> (Robustness, Vec<String>) {
    let top_n = candidates.len().min(3);
    let top =
        |w: Weights| -> Vec<(f64, String)> { order(candidates, &normalised(w)).into_iter().take(top_n).collect() };
    let codes = |t: &[(f64, String)]| -> Vec<String> { t.iter().map(|(_, a)| a.clone()).collect() };
    let baseline = top(base);
    let near_tie: Vec<String> =
        baseline.iter().filter(|(s, _)| baseline[0].0 - s < NEAR_TIE_POINTS).map(|(_, a)| a.clone()).collect();
    let baseline = codes(&baseline);
    let (mut changes, mut leaders, mut variants) = (Vec::new(), Vec::<(String, usize)>::new(), 0);
    for (i, (name, _, _)) in COMPONENTS.iter().enumerate() {
        for delta in [-SENSITIVITY_STEP, SENSITIVITY_STEP] {
            let mut raw = base;
            raw[i] = (raw[i] + delta).max(0.0);
            if raw.iter().sum::<f64>() <= 0.0 {
                continue;
            }
            variants += 1;
            let variant = codes(&top(raw));
            match leaders.iter_mut().find(|(a, _)| *a == variant[0]) {
                Some(leader) => leader.1 += 1,
                None => leaders.push((variant[0].clone(), 1)),
            }
            if variant != baseline {
                let what = if variant.iter().all(|a| baseline.contains(a)) { "reorders to" } else { "becomes" };
                changes.push(format!("{name} {:+.0}%: top {top_n} {what} {}", 100.0 * delta, variant.join(", ")));
            }
        }
    }
    leaders.sort_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    let near_tie = if near_tie.len() > 1 { near_tie } else { Vec::new() };
    (Robustness { stable: changes.is_empty(), top_n, variants, changes, leaders }, near_tie)
}

/// (weighted coverage, lower bound, upper bound), rounded so the bounds contain `score`.
fn bounds(score: f64, components: &[(String, f64, bool)], w: &Weights) -> (f64, f64, f64) {
    let weight_of = |imputed: bool| (0..5).filter(move |&i| components[i].2 == imputed).map(|i| w[i]);
    let missing: f64 = weight_of(true).sum();
    if missing <= 0.0 {
        return (1.0, score, score);
    }
    let observed: f64 = (0..5).filter(|&i| !components[i].2).map(|i| 100.0 * w[i] * components[i].1).sum();
    let lower = score.min((observed * 10.0).floor() / 10.0);
    let upper = score.max((((observed + 100.0 * missing) * 10.0).ceil() / 10.0).min(100.0));
    (round_dp(1.0 - missing, 4), lower, upper)
}

/// Airports by feasibility status, then score rank. A sourced cap on passengers or gates puts an
/// airport just after the potential airfield constraints (a bigger terminal cannot carry more than
/// the cap allows); a sourced cap on flights moves a terminal candidate into the airfield group.
pub fn terminal_fit_order(ctx: &Ctx, scores: &[AirportScore]) -> Vec<String> {
    let priority = |s: &AirportScore| -> f64 {
        let base: f64 = match s.feasibility_status.as_deref() {
            Some(feasibility::INVESTIGATE) => 0.0,
            Some(feasibility::AIRFIELD) => 1.0,
            Some(feasibility::INSUFFICIENT) => 2.0,
            Some(feasibility::WEAK) => 3.0,
            _ => 4.0,
        };
        let limits = ctx.refs.constraints_for(&s.airport);
        let has = |kinds: [&str; 2]| limits.iter().any(|c| kinds.contains(&c.kind.as_str()));
        if has(["passenger_cap", "gate_cap"]) {
            base.max(1.5)
        } else if has(["slot_controlled", "operations_cap"]) {
            base.max(1.0)
        } else {
            base
        }
    };
    let mut keyed: Vec<_> = scores.iter().map(|s| (priority(s), s.rank, &s.airport)).collect();
    keyed.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)));
    keyed.into_iter().map(|(_, _, a)| a.clone()).collect()
}

/// Score and rank with the fixed default weights. Airports below the universe size are excluded.
pub fn rank_airports(ctx: &Ctx, airports: &[String]) -> Ranking {
    rank_airports_weighted(ctx, airports, COMPONENTS.map(|c| c.2))
}

/// As [`rank_airports`] with raw weights in [`COMPONENTS`] order (non-negative, not all zero).
pub fn rank_airports_weighted(ctx: &Ctx, airports: &[String], raw: Weights) -> Ranking {
    let table = &ctx.kpis;
    let raw = if raw.iter().any(|w| *w < 0.0 || !w.is_finite()) || raw.iter().sum::<f64>() <= 0.0 {
        COMPONENTS.map(|c| c.2)
    } else {
        raw
    };
    let w = normalised(raw);
    let (mut candidates, mut excluded) = (Vec::new(), Vec::new());
    for code in unique_codes(airports) {
        match table.get(&code) {
            None => excluded.push((code, "no T-100 passenger traffic in the period".to_string())),
            Some(k) if k.passengers_t12m < UNIVERSE_MIN_PASSENGERS => excluded.push((
                code,
                format!(
                    "{} passengers in T12M, below the {} threshold",
                    thousands(k.passengers_t12m as f64, 0),
                    thousands(UNIVERSE_MIN_PASSENGERS as f64, 0)
                ),
            )),
            Some(k) => candidates.push((k, percentiles(table, k))),
        }
    }
    let codes: Vec<String> = candidates.iter().map(|(k, _)| k.airport.clone()).collect();
    let revenue = if codes.is_empty() { Vec::new() } else { compare_revenue(ctx, &codes) };

    let mut scores = Vec::new();
    for (i, (value, code)) in order(&candidates, &w).into_iter().enumerate() {
        let Some((k, pct)) = candidates.iter().find(|(k, _)| k.airport == code) else {
            continue;
        };
        let components: Vec<(String, f64, bool)> = (0..5)
            .map(|j| (COMPONENTS[j].0.to_string(), round_dp(pct[j].unwrap_or(NEUTRAL_PERCENTILE), 4), pct[j].is_none()))
            .collect();
        let mut flags: Vec<String> = (0..5)
            .filter(|&j| pct[j].is_none())
            .map(|j| format!("{} unavailable; treated as the median", COMPONENTS[j].1))
            .collect();
        if k.passengers_per_departure.unwrap_or(0.0) < LOW_PAX_PER_DEPARTURE {
            flags.push(
                "under 30 passengers per departure: small aircraft or all-cargo flights dominate, so \
                 departure-based measures overstate passenger activity"
                    .to_string(),
            );
        }
        let (coverage, lower, upper) = bounds(value, &components, &w);
        let screen = feasibility::assess(ctx, &code);
        let rev = revenue.iter().find(|r| r.airport == code);
        let gate = ctx.refs.gates_for(&code);
        scores.push(AirportScore {
            name: k.name.clone(),
            rank: i + 1,
            score: value,
            components,
            flags,
            weighted_coverage: coverage,
            score_lower_bound: lower,
            score_upper_bound: upper,
            provisional: coverage < PROVISIONAL_COVERAGE,
            feasibility_status: screen.as_ref().map(|f| f.status.clone()),
            constraint_signals: screen.as_ref().map(|f| f.signals.clone()).unwrap_or_default(),
            investment_implication: screen.as_ref().map(|f| f.implication.clone()),
            required_due_diligence: screen.map(|f| f.due_diligence).unwrap_or_default(),
            revenue_per_enplanement: rev.and_then(|r| r.revenue_per_enplanement).map(|v| round_dp(v, 2)),
            revenue_percentile: rev.and_then(|r| r.percentile),
            revenue_fiscal_year: rev.and_then(|r| r.fiscal_year),
            binding_constraints: limit_lines(ctx, &code),
            gates: gate.map(|g| g.gates),
            gate_basis: gate.map(|g| g.basis.clone()),
            passengers_per_gate: gate.map(|g| passengers_per_gate(k.passengers_t12m, g.gates)),
            airport: code,
        });
    }

    // Missing-data overlap among the top three: only where one side is provisional.
    let top = &scores[..scores.len().min(3)];
    let overlap = |s: &AirportScore| {
        top.iter().any(|o| {
            o.airport != s.airport
                && (s.provisional || o.provisional)
                && s.score_lower_bound <= o.score_upper_bound
                && o.score_lower_bound <= s.score_upper_bound
        })
    };
    let missing_data_overlap = top.iter().filter(|s| overlap(s)).map(|s| s.airport.clone()).collect();
    let (robustness, near_tie) = robustness(&candidates, raw);
    Ranking {
        terminal_fit_order: terminal_fit_order(ctx, &scores),
        missing_data_overlap,
        scores,
        excluded,
        weights: (0..5).map(|i| (COMPONENTS[i].0.to_string(), round_dp(w[i], 4))).collect(),
        robustness,
        near_tie,
        period: format!("T-100 {}; On-Time {}", table.t12m_label(), table.ontime_label()),
    }
}

pub fn render(_ctx: &Ctx, r: &Ranking) -> String {
    let mut out = vec![format!("Expansion-opportunity ranking ({})", r.period)];
    out.push("Terminal-fit shortlist (the answer to a terminal question): feasibility status group, then demand score; a sourced cap on passengers or gates places an airport after the airfield group, a sourced cap on flights moves a terminal candidate into it.".into());
    for (i, code) in r.terminal_fit_order.iter().enumerate() {
        let Some(s) = r.scores.iter().find(|s| &s.airport == code) else {
            continue;
        };
        let mut gate = String::new();
        if let (Some(gates), Some(basis)) = (s.gates, &s.gate_basis) {
            gate = format!("; {gates} gates ({basis})");
            if let Some(ppg) = s.passengers_per_gate.filter(|_| basis != "unspecified") {
                gate += &format!(", about {}k passengers/gate", thousands(ppg / 1000.0, 0));
            }
        }
        let status = s.feasibility_status.as_deref().unwrap_or("not screened");
        out.push(format!("  {:>2}. {code:<4} {status} (demand score {:.1}{gate})", i + 1, s.score));
    }
    out.push(format!(
        "Demand score = 100 x sum(weight x percentile among US airports with {}+ T12M passengers). Weights: {}",
        thousands(UNIVERSE_MIN_PASSENGERS as f64, 0),
        r.weights.iter().map(|(n, w)| format!("{n} {:.0}%", 100.0 * w)).collect::<Vec<_>>().join(", ")
    ));
    let header: String = r.weights.iter().map(|(n, _)| format!("  {n:>11}")).collect();
    out.push(format!(" #  Airport Score{header}"));
    for s in &r.scores {
        let cells: String = s
            .components
            .iter()
            .map(|(_, p, imp)| format!("  {:>9.0}%{}", 100.0 * p, if *imp { '*' } else { ' ' }))
            .collect();
        out.push(format!("{:>2}  {:<7} {:>5.1}{cells}", s.rank, s.airport, s.score));
    }
    out.push("   (columns are national percentiles; * = unavailable, scored at the median)".into());
    for s in &r.scores {
        out.extend(s.flags.iter().map(|f| format!("Note {}: {f}", s.airport)));
        if s.weighted_coverage < 1.0 {
            out.push(format!(
                "Bounds {}: {:.1}-{:.1} (weighted coverage {:.0}%{})",
                s.airport,
                s.score_lower_bound,
                s.score_upper_bound,
                100.0 * s.weighted_coverage,
                if s.provisional { ", provisional" } else { "" }
            ));
        }
        out.extend(s.binding_constraints.iter().map(|l| format!("Sourced limit {}: {l}", s.airport)));
    }
    if !r.missing_data_overlap.is_empty() {
        out.push(format!(
            "Order not settled by the data (missing-data bounds overlap): {}",
            r.missing_data_overlap.join(", ")
        ));
    }
    let revenue: Vec<String> = r
        .scores
        .iter()
        .filter_map(|s| {
            let pct = s.revenue_percentile.map_or(String::new(), |p| format!("p{:.0}, ", 100.0 * p));
            let year = s.revenue_fiscal_year.map_or("latest filing".to_string(), |y| format!("FY{y}"));
            Some(format!("{} ${:.2} ({pct}{year})", s.airport, s.revenue_per_enplanement?))
        })
        .collect();
    if !revenue.is_empty() {
        out.push(format!(
            "Revenue per enplanement (FAA Form 5100-127, whole airport, beside the score, not in it): {}",
            revenue.join("; ")
        ));
    }
    if !r.excluded.is_empty() {
        let shown: Vec<String> = r.excluded.iter().take(5).map(|(a, why)| format!("{a} ({why})")).collect();
        let more = r.excluded.len().saturating_sub(5);
        let more = if more > 0 { format!(" and {more} more") } else { String::new() };
        out.push(format!("Excluded {}: {}{more}", r.excluded.len(), shown.join(", ")));
    }
    let rb = &r.robustness;
    out.push(if rb.stable {
        format!(
            "Robustness: top {} unchanged in all {} weight variants (each weight +/-10 points)",
            rb.top_n, rb.variants
        )
    } else {
        format!(
            "Robustness: top {} changes in {} of {} weight variants (each weight +/-10 points); first place: {}",
            rb.top_n,
            rb.changes.len(),
            rb.variants,
            rb.leaders.iter().map(|(a, n)| format!("{a} {n}")).collect::<Vec<_>>().join(", ")
        )
    });
    if !r.near_tie.is_empty() {
        out.push(format!(
            "  Near tie: {} are within {NEAR_TIE_POINTS:.0} points of the leader; their order depends on the weights",
            r.near_tie.join(", ")
        ));
    }
    out.extend(rb.changes.iter().map(|c| format!("  - {c}")));
    out.push(format!(
        "Caveats: {} {} Gate counts are supporting evidence only (throughput per gate, not utilisation; compare only \
         within the same gate basis; no count = not checked) and change no score, rank or status.",
        feasibility::PROFITABILITY_NOTE,
        feasibility::METHOD
    ));
    out.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::geography::{airports_in_states, region_states};

    #[test]
    fn rounding_and_formatting() {
        assert_eq!(round_dp(2.675, 2), 2.67); // as Python: the binary value is just below the tie
        assert_eq!(round_dp(0.5, 0), 0.0);
        assert_eq!(thousands(66705.04, 1), "66,705.0");
        assert_eq!(thousands(100000.0, 0), "100,000");
        assert_eq!(thousands(999.0, 0), "999");
    }

    #[test]
    fn new_england_matches_v2() {
        let ctx = Ctx::load(None).unwrap();
        let r = rank_airports(&ctx, &airports_in_states(&ctx, &region_states("new-england").unwrap()));
        let c = |g, u, s, p, a| [g, u, s, p, a];
        let want = [
            ("BGR", 65.7, c(0.9452, 0.7215, 0.3662, 0.434, 0.5504), feasibility::WEAK),
            ("BOS", 64.0, c(0.2829, 0.8092, 0.932, 0.5104, 0.8969), feasibility::AIRFIELD),
            ("PWM", 63.6, c(0.4276, 0.875, 0.5855, 0.7604, 0.5811), feasibility::INVESTIGATE),
            ("BDL", 56.1, c(0.125, 0.8618, 0.761, 0.5521, 0.7259), feasibility::INVESTIGATE),
            ("BTV", 54.5, c(0.2171, 0.8004, 0.4759, 0.9271, 0.4583), feasibility::INVESTIGATE),
            ("HVN", 44.5, c(0.5768, 0.4846, 0.4846, 0.0243, 0.4978), feasibility::INSUFFICIENT),
            ("ACK", 44.0, c(0.7259, 0.011, 0.1031, 0.9757, 0.5241), feasibility::WEAK),
            ("PVD", 43.2, c(0.1996, 0.5241, 0.682, 0.2535, 0.6645), feasibility::WEAK),
            ("ORH", 38.2, c(0.9013, 0.1031, 0.0373, 0.5, 0.0329), feasibility::WEAK),
            ("MHT", 34.2, c(0.2697, 0.2478, 0.4539, 0.4062, 0.4715), feasibility::WEAK),
        ];
        assert_eq!(r.scores.len(), want.len());
        for (i, (s, (code, score, pct, status))) in r.scores.iter().zip(want).enumerate() {
            assert_eq!((s.airport.as_str(), s.rank, s.score), (code, i + 1, score));
            assert_eq!(s.components.iter().map(|c| c.1).collect::<Vec<_>>(), pct, "{code}");
            assert_eq!(s.feasibility_status.as_deref(), Some(status), "{code}");
            // only ORH pricing is imputed
            assert_eq!(s.components.iter().filter(|c| c.2).count(), usize::from(code == "ORH"), "{code}");
        }
        assert_eq!(r.terminal_fit_order, ["PWM", "BDL", "BTV", "BOS", "HVN", "BGR", "ACK", "PVD", "ORH", "MHT"]);
        assert_eq!(r.near_tie, ["BGR", "BOS", "PWM"]);
        let orh = &r.scores[8];
        assert_eq!((orh.weighted_coverage, orh.score_lower_bound, orh.score_upper_bound), (0.85, 30.6, 45.7));
        assert!(!orh.provisional && r.missing_data_overlap.is_empty());
        assert_eq!(r.excluded.len(), 47);
        assert_eq!(
            r.excluded[0],
            ("PSM".to_string(), "86,109 passengers in T12M, below the 100,000 threshold".to_string())
        );
        let rb = &r.robustness;
        assert_eq!((rb.stable, rb.top_n, rb.variants, rb.changes.len()), (false, 3, 10, 8));
        assert_eq!(rb.leaders, [("BGR".to_string(), 6), ("BOS".to_string(), 3), ("PWM".to_string(), 1)]);
        assert_eq!(rb.changes[0], "growth -10%: top 3 reorders to BOS, PWM, BGR");
        assert_eq!(rb.changes[7], "airfield +10%: top 3 reorders to BOS, BGR, PWM");
        let text = render(&ctx, &r);
        for want in [
            "1. PWM  investigate_terminal_expansion (demand score 63.6; 14 gates (all_passenger), about 91k passengers/gate)",
            "BGR $57.68 (p90, FY2025)",
            "Bounds ORH: 30.6-45.7 (weighted coverage 85%)",
            "Excluded 47: PSM",
        ] {
            assert!(text.contains(want), "missing {want} in:\n{text}");
        }
    }

    #[test]
    fn sourced_caps_reorder_terminal_fit() {
        let ctx = Ctx::load(None).unwrap();
        let codes: Vec<String> = ["SNA", "DAL", "PWM", "ZZZ"].iter().map(|s| s.to_string()).collect();
        let r = rank_airports(&ctx, &codes);
        assert_eq!(r.excluded, [("ZZZ".to_string(), "no T-100 passenger traffic in the period".to_string())]);
        // SNA (passenger cap) and DAL (gate cap) can never sit in the terminal-candidate group.
        let pos = |a: &str| r.terminal_fit_order.iter().position(|x| x == a).unwrap();
        assert!(pos("PWM") < pos("SNA") && pos("PWM") < pos("DAL"));
    }
}
