//! Congestion index: the mean national percentile of five congestion indicators.
//! Five indicators, each a percentile among US airports with 100k+ passengers; the index is their
//! unweighted mean (0..100, higher = more congested).
use serde::Serialize;

use crate::brief::{commas, num, round_to};
use crate::model::{Ctx, KpiTable};

pub const INDICATORS: [&str; 5] =
    ["taxi_out_min", "dep_delay_min", "delayed_15_share", "departures_per_runway", "load_factor"];

const CAVEATS: [&str; 4] = [
    "On-Time covers domestic flights of the larger reporting carriers only.",
    "Runway count is not runway capacity.",
    "Local limits (curfews, caps, slots) are not in the index; only sourced ones are listed, and an unlisted \
     airport is not checked, never unconstrained.",
    "Gate counts are supporting evidence only: throughput per gate, not utilisation; compare only within the \
     same gate basis.",
];

#[derive(Debug, Clone, Serialize)]
pub struct AirportCongestion {
    pub airport: String,
    pub name: String,
    pub index: Option<f64>,
    /// (KPI field, value, national percentile 0..1 rounded to 4 dp)
    pub indicators: Vec<(String, Option<f64>, Option<f64>)>,
    /// Sourced legal or regulatory limits; not part of the index. Empty = not checked.
    pub binding_constraints: Vec<String>,
    /// Sourced gate count; supporting evidence only. None = not checked.
    pub gate_evidence: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct CongestionComparison {
    pub airports: Vec<AirportCongestion>,
    pub unknown: Vec<String>,
    pub period: String,
}

/// Upper-cased codes, first occurrence kept.
pub(crate) fn unique_codes(airports: &[String]) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for code in airports.iter().map(|a| a.trim().to_uppercase()) {
        if !out.contains(&code) {
            out.push(code);
        }
    }
    out
}

/// One line per sourced limit: kind, the fact, and where it is from.
pub(crate) fn limit_lines(ctx: &Ctx, airport: &str) -> Vec<String> {
    let line = |c: &&crate::model::BindingConstraint| {
        format!("{}: {} (source: {}, checked {})", c.kind.replace('_', " "), c.detail, c.source_url, c.checked)
    };
    ctx.refs.constraints_for(airport).iter().map(line).collect()
}

/// T12M passengers per sourced gate (throughput, not utilisation).
pub(crate) fn passengers_per_gate(passengers_t12m: i64, gates: i64) -> f64 {
    round_to(passengers_t12m as f64 / gates as f64, 0)
}

/// One evidence line for the sourced gate count, None when not checked.
pub(crate) fn gate_line(ctx: &Ctx, airport: &str, passengers_t12m: i64) -> Option<String> {
    let g = ctx.refs.gates_for(airport)?;
    Some(format!(
        "{} gates ({} basis: {}) {}; {} T12M passengers per gate. Limitations: {} (source: {}, checked {})",
        g.gates,
        g.basis,
        g.definition,
        g.effective,
        commas(passengers_per_gate(passengers_t12m, g.gates) as i64),
        g.limitations,
        g.source_url,
        g.checked
    ))
}

pub fn compare_congestion(ctx: &Ctx, airports: &[String]) -> CongestionComparison {
    let (mut results, mut unknown) = (Vec::new(), Vec::new());
    for code in unique_codes(airports) {
        let Some(k) = ctx.kpis.get(&code) else {
            unknown.push(code);
            continue;
        };
        let raw = INDICATORS.map(|m| (m, KpiTable::metric(k, m)));
        let pct = raw.map(|(m, v)| ctx.kpis.percentile(m, v));
        let known: Vec<f64> = pct.iter().flatten().copied().collect();
        results.push(AirportCongestion {
            airport: k.airport.clone(),
            name: k.name.clone(),
            index: (!known.is_empty()).then(|| round_to(100.0 * known.iter().sum::<f64>() / known.len() as f64, 1)),
            indicators: raw.iter().zip(pct).map(|((m, v), p)| (m.to_string(), *v, p.map(|p| round_to(p, 4)))).collect(),
            binding_constraints: limit_lines(ctx, &k.airport),
            gate_evidence: gate_line(ctx, &k.airport, k.passengers_t12m),
        });
    }
    results.sort_by(|a, b| b.index.unwrap_or(0.0).total_cmp(&a.index.unwrap_or(0.0)));
    CongestionComparison { airports: results, unknown, period: ctx.kpis.period() }
}

pub fn render(c: &CongestionComparison) -> String {
    let mut out = vec![
        format!("Congestion comparison ({})", c.period),
        "Index = mean national percentile of five indicators among US airports with 100k+ passengers (0-100, higher = more congested).".to_string(),
    ];
    for a in &c.airports {
        let index = a.index.map_or("n/a".to_string(), |i| format!("{i:.1} / 100"));
        out.push(format!("{} {}: index {index}", a.airport, a.name));
        for (metric, value, pct) in &a.indicators {
            let value = match value {
                None => "n/a".to_string(),
                Some(v) if metric.ends_with("share") || metric == "load_factor" => {
                    format!("{:.1}%", 100.0 * v)
                }
                Some(v) => num(Some(*v), 1),
            };
            let pct = pct.map_or("n/a".to_string(), |p| format!("{:.0}%", 100.0 * p));
            out.push(format!("  {metric:<22} {value:>10}   percentile {pct}"));
        }
        out.extend(a.binding_constraints.iter().map(|l| format!("  sourced limit: {l}")));
        out.extend(a.gate_evidence.iter().map(|g| format!("  gates: {g}")));
    }
    if !c.unknown.is_empty() {
        out.push(format!("Unknown airports: {}", c.unknown.join(", ")));
    }
    out.extend(CAVEATS.iter().map(|c| format!("Caveat: {c}")));
    out.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn duplicates_and_unknown_codes_and_render() {
        let ctx = crate::data::test_ctx();
        let c = compare_congestion(ctx, &["sna".to_string(), "LAX".to_string(), "ZZZ".to_string(), "SNA".to_string()]);
        let got: Vec<_> = c.airports.iter().map(|a| a.airport.as_str()).collect();
        assert_eq!(got, ["LAX", "SNA"]);
        assert_eq!(c.unknown, ["ZZZ"]);
        let text = render(&c);
        for want in ["index 66.4 / 100", "66,705.0", "81.9%", "percentile 97%", "passenger cap", "Caveat: Runway count"]
        {
            assert!(text.contains(want), "missing {want} in:\n{text}");
        }
    }
}
