//! The brief's four example questions, answered offline from data only.
use anyhow::{Context, Result};

use crate::model::Ctx;
use crate::{congestion, geography, long_haul, scoring, unmet};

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
