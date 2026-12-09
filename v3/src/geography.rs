//! Regions and airport lookup (worker 2): port of v2 analytics/geography.py.
use crate::model::Ctx;

/// US Census Bureau divisions: https://www2.census.gov/geo/pdfs/maps-data/maps/reference/us_regdiv.pdf
const REGIONS: [(&str, &[&str]); 9] = [
    ("new-england", &["CT", "MA", "ME", "NH", "RI", "VT"]),
    ("middle-atlantic", &["NJ", "NY", "PA"]),
    ("east-north-central", &["IL", "IN", "MI", "OH", "WI"]),
    ("west-north-central", &["IA", "KS", "MN", "MO", "ND", "NE", "SD"]),
    ("south-atlantic", &["DC", "DE", "FL", "GA", "MD", "NC", "SC", "VA", "WV"]),
    ("east-south-central", &["AL", "KY", "MS", "TN"]),
    ("west-south-central", &["AR", "LA", "OK", "TX"]),
    ("mountain", &["AZ", "CO", "ID", "MT", "NM", "NV", "UT", "WY"]),
    ("pacific", &["AK", "CA", "HI", "OR", "WA"]),
];

/// States of a Census division; accepts "New England", "new_england", "new-england".
pub fn region_states(region: &str) -> Option<Vec<&'static str>> {
    let key = region.trim().to_lowercase().replace([' ', '_'], "-");
    REGIONS.iter().find(|(name, _)| *name == key).map(|(_, states)| states.to_vec())
}

/// Every airport with T-100 traffic in these states, busiest first (ties by code).
pub fn airports_in_states(ctx: &Ctx, states: &[&str]) -> Vec<String> {
    let wanted: Vec<String> = states.iter().map(|s| s.to_uppercase()).collect();
    let mut rows: Vec<_> =
        ctx.kpis.rows.values().filter(|k| k.state.as_ref().is_some_and(|s| wanted.contains(s))).collect();
    rows.sort_by(|a, b| b.passengers_t12m.cmp(&a.passengers_t12m).then_with(|| a.airport.cmp(&b.airport)));
    rows.iter().map(|k| k.airport.clone()).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn regions_and_candidates() {
        assert_eq!(region_states(" New England "), Some(vec!["CT", "MA", "ME", "NH", "RI", "VT"]));
        assert_eq!(region_states("atlantis"), None);
        let ctx = Ctx::load(None).unwrap();
        let ne = airports_in_states(&ctx, &region_states("new_england").unwrap());
        assert_eq!(ne.len(), 57); // 10 ranked + 47 below the 100k threshold, as v2
        assert_eq!(&ne[..3], ["BOS", "BDL", "PVD"]);
    }
}
