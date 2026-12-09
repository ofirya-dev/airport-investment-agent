//! The brief's four example questions, answered offline from data only,
//! plus the number formatting the text renderers share (thousands separators, percentages).
use anyhow::{Context, Result};

use crate::model::Ctx;
use crate::{congestion, geography, long_haul, scoring, unmet};

/// `1234567` -> `1,234,567`.
pub fn commas(n: i64) -> String {
    let digits = n.unsigned_abs().to_string();
    let mut out = String::from(if n < 0 { "-" } else { "" });
    for (i, c) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i).is_multiple_of(3) {
            out.push(',');
        }
        out.push(c);
    }
    out
}

/// Thousands-separated number with `digits` decimals, or `n/a`.
pub fn num(value: Option<f64>, digits: usize) -> String {
    let Some(v) = value else { return "n/a".into() };
    let text = format!("{v:.digits$}");
    let (int, frac) = text.split_once('.').unwrap_or((&text, ""));
    let (sign, int) = int.strip_prefix('-').map_or(("", int), |i| ("-", i));
    let int = commas(int.parse().unwrap_or(0));
    if frac.is_empty() { format!("{sign}{int}") } else { format!("{sign}{int}.{frac}") }
}

/// Share as a percentage with `digits` decimals, or `n/a`.
pub fn pct(value: Option<f64>, digits: usize) -> String {
    value.map_or("n/a".into(), |v| format!("{:.digits$}%", v * 100.0))
}

/// `x` to `digits` decimals, correctly rounded on the exact binary value.
pub fn round_to(x: f64, digits: usize) -> f64 {
    format!("{x:.digits$}").parse().unwrap_or(x)
}

pub fn brief(ctx: &Ctx) -> Result<String> {
    let states = geography::region_states("new-england").unwrap_or_default();
    let new_england = geography::airports_in_states(ctx, &states);
    let anc = long_haul::long_haul_share(ctx, "ANC", long_haul::DEFAULT_THRESHOLD_MI)
        .context("ANC is not in the snapshot")?;
    let sfo =
        unmet::unmet_demand(ctx, "SFO", unmet::DEFAULT_TARGET_LOAD_FACTOR).context("SFO is not in the snapshot")?;
    let pair = ["LAX".to_string(), "SNA".to_string()];
    let sections = [
        (
            "Which airports in New England are strong candidates for terminal expansion?",
            scoring::render(&scoring::rank_airports(ctx, &new_england)),
        ),
        (
            "Compare LA and Santa Ana airport congestion levels.",
            congestion::render(&congestion::compare_congestion(ctx, &pair)),
        ),
        ("What is the percentage of long haul flights out of Anchorage airport?", long_haul::render(&anc)),
        ("What is the unmet flight demand in SFO airport and why?", unmet::render(&sfo)),
    ];
    Ok(sections.iter().map(|(q, a)| format!("\n=== {q}\n{}\n", a.trim_end())).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rounding_and_formatting() {
        assert_eq!(round_to(2.675, 2), 2.67); // the binary value is just below the tie
        assert_eq!(round_to(0.5, 0), 0.0);
        assert_eq!(num(Some(66705.04), 1), "66,705.0");
        assert_eq!(
            (num(Some(-1234.5), 0), num(Some(999.0), 0), num(None, 1)),
            ("-1,234".into(), "999".into(), "n/a".into())
        );
        assert_eq!((commas(100_000), commas(-1_234_567)), ("100,000".to_string(), "-1,234,567".to_string()));
        assert_eq!(pct(Some(0.817), 1), "81.7%");
    }
}
