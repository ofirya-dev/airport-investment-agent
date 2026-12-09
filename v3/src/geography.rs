//! Regions and airport name resolution, so questions can use everyday names.
//!
//! Regions are the US Census Bureau divisions. Name resolution is deliberately simple: an exact
//! code first, then a known abbreviation, then city and airport-name matches ordered by traffic.
//! Ambiguity is returned to the caller, never hidden.
use serde::Serialize;

use crate::model::{Ctx, Kpis};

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

/// Everyday abbreviations that do not appear in airport or city names.
const ALIASES: [(&str, &str); 7] = [
    ("la", "los angeles"),
    ("sf", "san francisco"),
    ("nyc", "new york"),
    ("dc", "washington"),
    ("oc", "santa ana"),
    ("orange county", "santa ana"),
    ("vegas", "las vegas"),
];
const MAX_CANDIDATES: usize = 5;

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Candidate {
    pub airport: String,
    pub name: String,
    pub city: Option<String>,
    pub state: Option<String>,
    pub passengers_t12m: i64,
}

#[derive(Debug, Clone, Serialize)]
pub struct Resolution {
    pub query: String,
    /// Busiest first; more than one means the caller must choose or ask.
    pub candidates: Vec<Candidate>,
    pub ambiguous: bool,
    pub note: String,
}

/// Most T12M passengers first, ties by code.
fn busiest_first(rows: &mut [&Kpis]) {
    rows.sort_by(|a, b| b.passengers_t12m.cmp(&a.passengers_t12m).then_with(|| a.airport.cmp(&b.airport)));
}

/// Airports a loose name may mean: a three-letter code matches itself; otherwise the query (or
/// the name its abbreviation stands for) is looked for inside city and airport names, then the text
/// before a comma ("Portland, ME", kept to that state when a two-letter code follows).
pub fn resolve_airport(ctx: &Ctx, query: &str) -> Resolution {
    let text = query.trim();
    let candidate = |k: &Kpis| Candidate {
        airport: k.airport.clone(),
        name: k.name.clone(),
        city: k.city.clone(),
        state: k.state.clone(),
        passengers_t12m: k.passengers_t12m,
    };
    let done = |candidates: Vec<Candidate>, note: &str| Resolution {
        query: query.into(),
        ambiguous: candidates.len() > 1,
        candidates,
        note: note.into(),
    };
    if let Some(k) = ctx.kpis.get(text).filter(|_| text.chars().count() == 3) {
        return done(vec![candidate(k)], "matched an airport code");
    }
    let find = |text: &str| -> Vec<&Kpis> {
        let lower = text.trim().to_lowercase();
        let needle = ALIASES.iter().find(|(short, _)| *short == lower).map_or(lower.as_str(), |(_, full)| full);
        let within = |field: &str| field.to_lowercase().contains(needle);
        ctx.kpis.rows.values().filter(|k| k.city.as_deref().is_some_and(within) || within(&k.name)).collect()
    };
    let mut matches = find(text);
    // "Anchorage airport", "Boston Logan International": retry without generic trailing words.
    let generic = ["airport", "international", "intl", "regional", "intl."];
    let mut words: Vec<&str> = text.split_whitespace().collect();
    while matches.is_empty() && words.len() > 1 && generic.contains(&words[words.len() - 1].to_lowercase().as_str()) {
        words.pop();
        matches = find(&words.join(" "));
    }
    // "City, ST": the city alone, kept to the state when a two-letter code follows the comma.
    if let (true, Some((city, state))) = (matches.is_empty(), text.split_once(',')) {
        let state = state.trim().to_uppercase();
        matches = find(city);
        if state.len() == 2 {
            matches.retain(|k| k.state.as_deref() == Some(state.as_str()));
        }
    }
    busiest_first(&mut matches);
    let candidates: Vec<Candidate> = matches.into_iter().take(MAX_CANDIDATES).map(candidate).collect();
    let note = match candidates.len() {
        0 => "no airport matched; try a code or a city name",
        1 => "single match",
        _ => "several airports match; candidates are ordered by passenger traffic",
    };
    done(candidates, note)
}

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
    busiest_first(&mut rows);
    rows.iter().map(|k| k.airport.clone()).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn regions_and_candidates() {
        assert_eq!(region_states(" New England "), Some(vec!["CT", "MA", "ME", "NH", "RI", "VT"]));
        assert_eq!(region_states("atlantis"), None);
        let ctx = crate::data::test_ctx();
        let ne = airports_in_states(ctx, &region_states("new_england").unwrap());
        assert_eq!(ne.len(), 57); // 10 in the percentile universe + 47 below its 100k-passenger floor
        assert_eq!(&ne[..3], ["BOS", "BDL", "PVD"]);
    }

    fn codes(query: &str) -> (Vec<String>, bool) {
        let r = resolve_airport(crate::data::test_ctx(), query);
        assert_eq!(r.ambiguous, r.candidates.len() > 1, "{query}");
        (r.candidates.into_iter().map(|c| c.airport).collect(), r.ambiguous)
    }

    #[test]
    fn everyday_names_resolve_to_codes() {
        let one = |code: &str| (vec![code.to_string()], false);
        for query in ["LA", "la", "Los Angeles", " lax "] {
            assert_eq!(codes(query), one("LAX"), "{query}");
        }
        for query in ["Santa Ana", "Orange County", "OC", "John Wayne", "SNA"] {
            assert_eq!(codes(query), one("SNA"), "{query}");
        }
        assert_eq!(resolve_airport(crate::data::test_ctx(), "sfo").note, "matched an airport code");
        assert_eq!(codes("Anchorage airport").0[0], "ANC");
    }

    #[test]
    fn ambiguous_names_list_candidates_busiest_first() {
        // A city with several airports is reported as ambiguous, the main airport first.
        assert_eq!(codes("Anchorage"), (vec!["ANC".into(), "MRI".into()], true));
        assert_eq!(codes("San Francisco"), (vec!["SFO".into(), "OAK".into()], true));
        assert_eq!(codes("SF").0[0], "SFO");
        // Portland is Oregon or Maine: both are returned, neither is chosen silently.
        let (portland, ambiguous) = codes("Portland");
        assert!(ambiguous && portland[..2] == ["PDX", "PWM"]);
        let r = resolve_airport(crate::data::test_ctx(), "New York");
        assert_eq!(r.candidates.len(), MAX_CANDIDATES);
        assert!(r.candidates.windows(2).all(|w| w[0].passengers_t12m >= w[1].passengers_t12m));
    }

    #[test]
    fn city_comma_state_narrows_to_the_state() {
        assert!(codes("Portland, Maine").0.contains(&"PWM".to_string()));
        assert_eq!(codes("Portland, ME"), (vec!["PWM".to_string()], false));
    }

    #[test]
    fn unmatched_names_return_nothing_rather_than_a_guess() {
        for query in ["Atlantis", "Atlantis, ZZ", "ZZZ"] {
            let r = resolve_airport(crate::data::test_ctx(), query);
            assert!(r.candidates.is_empty() && !r.ambiguous && r.note.starts_with("no airport matched"), "{query}");
        }
    }
}
