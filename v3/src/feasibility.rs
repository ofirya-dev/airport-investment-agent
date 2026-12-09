//! Feasibility screen: one status per airport, shown beside the score and never part of it.
//! Sits beside the expansion score and never changes it: from the national percentiles it sorts
//! an airport into one of four screening categories. Rules are uncalibrated assumptions.
use serde::Serialize;

use crate::model::{Ctx, KpiTable};

pub const PRESSURE_PERCENTILE: f64 = 0.75;
pub const MIN_AIRFIELD_SIGNALS: usize = 2;
pub const LOW_PAX_PER_DEPARTURE: f64 = 30.0;

pub const INVESTIGATE: &str = "investigate_terminal_expansion";
pub const AIRFIELD: &str = "potential_airfield_constraint";
pub const INSUFFICIENT: &str = "insufficient_evidence";
pub const WEAK: &str = "weak_demand_signal";

pub const METHOD: &str = "Screening rules, not calibrated: a signal is elevated at or above the 75% national \
    percentile. High demand = elevated load factor, or elevated growth and fare premium together. Elevated \
    airfield pressure = at least 2 elevated airfield signals (taxi-out, delays, departures per runway). Fewer \
    than 2 usable airfield signals or no load factor = insufficient evidence.";
pub const PROFITABILITY_NOTE: &str = "Demand opportunity is not profitability: capex, operating costs, the \
    revenue the airport would capture and actual terminal and gate capacity are not in the data; \
    payback_screen gives a simple payback from the investor's capex and the airport's filed revenue and margin.";

/// (group, KPI field) in evidence order; fare premium is supporting evidence only.
const SIGNALS: [(&str, &str); 6] = [
    ("demand", "load_factor"),
    ("demand", "growth_yoy"),
    ("supporting", "fare_premium"),
    ("airfield", "taxi_out_min"),
    ("airfield", "delayed_15_share"),
    ("airfield", "departures_per_runway"),
];

#[derive(Debug, Clone, Serialize)]
pub struct Feasibility {
    pub status: String, // investigate_terminal_expansion | potential_airfield_constraint | insufficient_evidence | weak_demand_signal
    /// e.g. "airfield taxi_out_min p91 elevated"
    pub signals: Vec<String>,
    pub implication: String,
    pub due_diligence: Vec<String>,
}

/// Screen one airport from its national percentiles, given in [`SIGNALS`] order.
pub fn classify(percentiles: [Option<f64>; 6], departures_inflated: bool) -> Feasibility {
    let mut pct = percentiles;
    let mut signals = Vec::new();
    for (i, (group, field)) in SIGNALS.iter().enumerate() {
        let mut note = "unavailable";
        if i == 5 && departures_inflated && pct[i].is_some() {
            (pct[i], note) = (None, "not used: low passengers per departure inflate departures");
        }
        signals.push(match pct[i] {
            None => format!("{group} {field} {note}"),
            Some(p) => {
                let flag = if p >= PRESSURE_PERCENTILE { " elevated" } else { "" };
                format!("{group} {field} p{:.0}{flag}", 100.0 * p)
            }
        });
    }
    let elevated = |i: usize| pct[i].is_some_and(|p| p >= PRESSURE_PERCENTILE);
    let usable = pct[3..].iter().flatten().count();
    let elevated_airfield = (3..6).filter(|&i| elevated(i)).count();
    let high_demand = elevated(0) || (elevated(1) && elevated(2));

    let (status, implication, due): (&str, String, &[&str]) = if pct[0].is_none() || usable < MIN_AIRFIELD_SIGNALS {
        let why = if pct[0].is_none() {
            "load factor is unavailable".to_string()
        } else {
            format!("only {usable} usable airfield signal(s)")
        };
        (
            INSUFFICIENT,
            format!(
                "Not enough evidence to screen: {why}. The opportunity score stands, but no feasibility conclusion is drawn."
            ),
            &["the missing operational data (On-Time delays and taxi-out) before screening"],
        )
    } else if !high_demand {
        let growth = if elevated(1) { ", even though growth is high" } else { "" };
        (
            WEAK,
            format!(
                "Demand pressure is not established: load factor is below the 75% national percentile{growth}. \
                 A high score here rests on other components; confirm demand before a terminal."
            ),
            &["whether growth persists and seats are filling before committing capital"],
        )
    } else if elevated_airfield >= MIN_AIRFIELD_SIGNALS {
        (
            AIRFIELD,
            "Strong demand opportunity, but terminal-only expansion may not resolve the limiting constraint. \
             Investigate runway capacity, slots, gate utilisation and peak-hour operations before advancing."
                .into(),
            &[
                "runway capacity and peak-hour operations",
                "slot or operating-hour limits",
                "gate utilisation by hour",
                "airline plans for the airport",
            ],
        )
    } else {
        (
            INVESTIGATE,
            "Candidate for terminal-expansion due diligence. Available airfield indicators do not show strong \
             pressure, but actual terminal capacity and gate utilisation are not established."
                .into(),
            &[
                "terminal and gate capacity against peak-hour passengers",
                "airline commitments to add flights",
                "project capex and the revenue the airport would capture",
            ],
        )
    };
    Feasibility {
        status: status.into(),
        signals,
        implication,
        due_diligence: due.iter().map(|s| s.to_string()).collect(),
    }
}

/// Screen one airport against the national reference universe; None for an unknown code.
pub fn assess(ctx: &Ctx, airport: &str) -> Option<Feasibility> {
    let k = ctx.kpis.get(airport)?;
    let pct = SIGNALS.map(|(_, field)| ctx.kpis.percentile(field, KpiTable::metric(k, field)));
    Some(classify(pct, k.passengers_per_departure.unwrap_or(0.0) < LOW_PAX_PER_DEPARTURE))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn status(p: [Option<f64>; 6], inflated: bool) -> String {
        classify(p, inflated).status
    }

    #[test]
    fn rules() {
        let (hi, lo) = (Some(0.75), Some(0.74));
        assert_eq!(status([hi, lo, lo, lo, lo, lo], false), INVESTIGATE);
        assert_eq!(status([lo, hi, hi, lo, lo, lo], false), INVESTIGATE);
        assert_eq!(status([lo, lo, hi, hi, hi, hi], false), WEAK); // fare premium alone is not demand
        assert_eq!(status([hi, lo, lo, hi, hi, lo], false), AIRFIELD);
        assert_eq!(status([hi, lo, lo, hi, None, hi], true), INSUFFICIENT); // runway signal dropped
        assert_eq!(status([None, hi, hi, hi, hi, hi], false), INSUFFICIENT);
        let f = classify([hi, lo, None, Some(0.906), lo, hi], true);
        assert_eq!(f.signals[3], "airfield taxi_out_min p91 elevated");
        assert_eq!(f.signals[2], "supporting fare_premium unavailable");
        assert!(f.signals[5].contains("not used"));
    }
}
