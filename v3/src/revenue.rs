//! FAA Form 127 revenue per enplanement, from each airport's latest filing.
//! Whole-airport operating revenue for one sponsor fiscal year over that filing's enplanements,
//! placed as a percentile among universe airports with a value. Not terminal-specific, not a forecast.
use serde::Serialize;

use crate::model::{CatsFiling, Ctx};

#[derive(Debug, Clone, Serialize)]
pub struct AirportRevenue {
    pub airport: String,
    pub fiscal_year: Option<i32>,
    pub operating_revenue_usd: Option<i64>,
    pub enplanements: Option<i64>,
    pub revenue_per_enplanement: Option<f64>,
    pub percentile: Option<f64>,
    pub note: Option<String>,
}

/// FAA location id: the ICAO code without its "K" in the contiguous US, else the IATA code
/// (usually the same, but AZA is IWA and HHH is HXD).
fn faa_loc_id<'a>(iata: &'a str, icao: Option<&'a str>) -> &'a str {
    match icao {
        Some(c) if c.chars().count() == 4 && c.starts_with('K') && c[1..].chars().all(char::is_alphanumeric) => &c[1..],
        _ => iata,
    }
}

/// The fiscal year compared: the latest one with any filing.
fn latest_year(ctx: &Ctx) -> Option<i32> {
    ctx.snap.cats.iter().map(|f| f.fiscal_year).max()
}

/// Latest-fiscal-year filing for an airport (IATA code; mapped to the FAA LOC ID the filing uses).
/// A location id matching no airport's IATA code is looked up as filed, unless it is the
/// location id of another airport.
pub fn filing<'a>(ctx: &'a Ctx, airport: &str) -> Option<&'a CatsFiling> {
    let code = airport.trim().to_uppercase();
    let year = latest_year(ctx)?;
    let loc_of = |a: &'a crate::model::Airport| faa_loc_id(&a.airport, a.icao.as_deref());
    let loc = match ctx.snap.airports.iter().find(|a| a.airport == code) {
        Some(a) => loc_of(a),
        None if ctx.snap.airports.iter().any(|a| loc_of(a) == code) => return None,
        None => code.as_str(),
    };
    ctx.snap.cats.iter().find(|f| f.fiscal_year == year && f.airport == loc)
}

/// Four decimals, correctly rounded on the exact binary value.
fn round4(x: f64) -> f64 {
    format!("{x:.4}").parse().unwrap_or(x)
}

/// Revenue per enplanement for each airport, with its percentile in the scoring universe.
pub fn compare_revenue(ctx: &Ctx, airports: &[String]) -> Vec<AirportRevenue> {
    let universe = &ctx.kpis.universe;
    let peers: Vec<f64> = universe.iter().filter_map(|code| filing(ctx, code)?.revenue_per_enplanement).collect();
    let year = latest_year(ctx);
    airports
        .iter()
        .map(|raw| {
            let code = raw.trim().to_uppercase();
            let filed = filing(ctx, &code);
            let value = filed.and_then(|f| f.revenue_per_enplanement);
            let note = if filed.is_none() {
                let fy = year.map(|y| format!("FY{y} ")).unwrap_or_default();
                Some(format!("no {fy}Form 127 filing in CATS for this airport"))
            } else if value.is_none() {
                Some("filing has no enplanements, so no per-enplanement figure".to_string())
            } else if !universe.contains(&code) {
                Some("outside the 100,000-passenger universe; percentile is against that universe".to_string())
            } else {
                None
            };
            AirportRevenue {
                airport: code,
                fiscal_year: filed.map(|f| f.fiscal_year),
                operating_revenue_usd: filed.and_then(|f| f.operating_revenue_usd),
                enplanements: filed.and_then(|f| f.enplanements),
                revenue_per_enplanement: value,
                percentile: value.and_then(|v| crate::kpis::percentile_of(&peers, v)).map(round4),
                note,
            }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Reference values computed independently with SQL (DuckDB) over the same snapshot.
    #[test]
    fn revenue_matches_reference_values() {
        let ctx = crate::data::test_ctx();
        let codes: Vec<String> = ["bos", "PWM", "ORH", "AZA", "SFO", "ZZZ"].map(String::from).to_vec();
        let got = compare_revenue(ctx, &codes);
        let expected = [
            ("BOS", 1_062_670_431, 21_823_395, 48.69, 0.8303),
            ("PWM", 34_545_695, 1_278_219, 27.03, 0.2149),
            ("ORH", 3_207_512, 111_280, 28.82, 0.2692),
            ("AZA", 30_950_228, 1_004_953, 30.8, 0.3529),
            ("SFO", 1_369_248_462, 26_965_912, 50.78, 0.8484),
        ];
        for (r, (code, revenue, enplanements, per, pct)) in got.iter().zip(expected) {
            assert_eq!((r.airport.as_str(), r.fiscal_year, r.note.as_deref()), (code, Some(2025), None));
            assert_eq!((r.operating_revenue_usd, r.enplanements), (Some(revenue), Some(enplanements)), "{code}");
            assert_eq!((r.revenue_per_enplanement, r.percentile), (Some(per), Some(pct)), "{code}");
        }
        let zzz = &got[5];
        assert_eq!((zzz.fiscal_year, zzz.percentile), (None, None));
        assert_eq!(zzz.note.as_deref(), Some("no FY2025 Form 127 filing in CATS for this airport"));
        assert_eq!(filing(ctx, "AZA").unwrap().airport, "IWA");
        assert!(filing(ctx, "IWA").is_none()); // another airport's location id, not an IATA code
        let with_data =
            ctx.kpis.universe.iter().filter(|c| filing(ctx, c).is_some_and(|f| f.revenue_per_enplanement.is_some()));
        assert_eq!(with_data.count(), 221);
    }
}
