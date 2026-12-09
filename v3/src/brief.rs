//! The brief's four example questions, answered offline from data only.
//! Each answer leads with a short verdict, then the evidence the tools print.
use anyhow::{Context, Result};

use crate::model::{Ctx, commas, pct};
use crate::{congestion, geography, long_haul, scoring, unmet};

/// Where the numbers come from and how current they are, printed once above the answers.
fn data_line(ctx: &Ctx) -> String {
    let sources: Vec<String> = ctx.snap.sources.iter().map(|s| format!("  - {} ({})", s.title, s.coverage)).collect();
    format!(
        "Data: committed public-API snapshot built {}; rebuild it from the APIs with `airport refresh` (a `--features refresh` build).\n{}\n",
        if ctx.snap.built_at.is_empty() { "(date not recorded)" } else { &ctx.snap.built_at },
        sources.join("\n")
    )
}

fn ranking_verdict(r: &scoring::Ranking) -> String {
    let shortlist: Vec<&str> = r
        .scores
        .iter()
        .filter(|s| s.feasibility_status.as_deref() == Some("investigate_terminal_expansion"))
        .map(|s| s.airport.as_str())
        .collect();
    let top = r.scores.first().map_or(String::new(), |s| format!("{} ({:.1})", s.airport, s.score));
    format!(
        "Verdict: shortlist {} for terminal expansion.\n\
         Highest demand score is {top}, but a high score alone does not shortlist: see each status below.\n{}",
        if shortlist.is_empty() { "none".to_string() } else { shortlist.join(", ") },
        if !r.near_tie.is_empty() {
            format!("{} are a near tie: their order depends on the weights.", r.near_tie.join(", "))
        } else if r.robustness.stable {
            "The top of the order holds under +/-10 point weight changes.".to_string()
        } else {
            "The top order changes under some weight variants: see Robustness.".to_string()
        }
    )
}

fn congestion_verdict(c: &congestion::CongestionComparison) -> String {
    let parts: Vec<String> = c
        .airports
        .iter()
        .map(|a| format!("{} {}", a.airport, a.index.map_or("n/a".to_string(), |i| format!("{i:.1}/100"))))
        .collect();
    let first = c.airports.first().map_or("", |a| a.airport.as_str());
    format!(
        "Verdict: {first} is the more congested airport (index {}).\n\
         The index is a percentile average of five indicators; sourced local limits (caps, curfews) are listed separately.",
        parts.join(" vs ")
    )
}

fn long_haul_verdict(l: &long_haul::LongHaulShare) -> String {
    format!(
        "Verdict: it depends on which flights count (long haul = {}+ mi).\n\
         {} of all departures (incl. cargo), {} of passenger-service departures, {} of domestic passenger flights.",
        commas(l.threshold_mi),
        pct(l.all_departures_share, 1),
        pct(l.passenger_service_share, 1),
        pct(l.domestic_long_haul_share, 1)
    )
}

fn unmet_verdict(u: &unmet::UnmetDemand) -> String {
    let why: Vec<&str> =
        u.evidence.iter().filter(|e| e.percentile.is_some_and(|p| p >= 0.75)).map(|e| e.signal.as_str()).collect();
    format!(
        "Verdict: about {} seats ({} equivalent departures) of capacity pressure in the last 12 months at a {}% target load factor.\n\
         Why: {} are at or above the 75th national percentile. This is a proxy: travellers turned away are not observed.",
        commas(u.seat_shortfall_t12m),
        u.extra_departures_t12m.map_or("n/a".to_string(), commas),
        (100.0 * u.target_load_factor).round(),
        if why.is_empty() { "no signal".to_string() } else { why.join(", ") }
    )
}

pub fn brief(ctx: &Ctx) -> Result<String> {
    let states = geography::region_states("new-england").unwrap_or_default();
    let new_england = geography::airports_in_states(ctx, &states);
    let anc = long_haul::long_haul_share(ctx, "ANC", long_haul::DEFAULT_THRESHOLD_MI)
        .context("ANC is not in the snapshot")?;
    let sfo =
        unmet::unmet_demand(ctx, "SFO", unmet::DEFAULT_TARGET_LOAD_FACTOR).context("SFO is not in the snapshot")?;
    let pair = ["LAX".to_string(), "SNA".to_string()];
    let ranking = scoring::rank_airports(ctx, &new_england);
    let congestion = congestion::compare_congestion(ctx, &pair);
    let sections = [
        (
            "Which airports in New England are strong candidates for terminal expansion?",
            ranking_verdict(&ranking),
            scoring::render(&ranking),
        ),
        (
            "Compare LA and Santa Ana airport congestion levels.",
            congestion_verdict(&congestion),
            congestion::render(&congestion),
        ),
        (
            "What is the percentage of long haul flights out of Anchorage airport?",
            long_haul_verdict(&anc),
            long_haul::render(&anc),
        ),
        ("What is the unmet flight demand in SFO airport and why?", unmet_verdict(&sfo), unmet::render(&sfo)),
    ];
    let answers: String = sections
        .iter()
        .map(|(q, verdict, evidence)| format!("\n=== {q}\n{verdict}\n--- Evidence\n{}\n", evidence.trim_end()))
        .collect();
    Ok(format!("{}{answers}", data_line(ctx)))
}
