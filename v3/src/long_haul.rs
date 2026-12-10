//! Long-haul share of departures, counted route by route.
//!
//! Long-haul has no single definition, so the threshold is a parameter (default 3,000 statute
//! miles; 2,485 mi = 4,000 km is the other common one). On-Time gives the exact domestic share
//! for reporting passenger carriers; T-100 segments give every carrier, counted route by route
//! ("direct"). Without usable segments the all-departures share falls back to an estimate.
use std::collections::BTreeMap;

use serde::Serialize;

use crate::model::{Ctx, Kpis, OntimeRoute, commas, num, pct};

pub const DEFAULT_THRESHOLD_MI: i64 = 3000;
pub const ALTERNATIVE_THRESHOLD_MI: i64 = 2485;
const SEGMENTS: &str = "t100_segment_month";
const DIRECT: &str = "direct (T-100 segments)";
const FALLBACK: &str = "estimate (fallback)";
const RECONCILE_TOLERANCE: f64 = 0.02; // route-level vs airport-level departures
/// T-100 service classes: F scheduled and L non-scheduled passenger; G and P all-cargo.
const POPULATIONS: [&str; 5] =
    ["all departures", "passenger service (classes F, L)", "cargo service (classes G, P)", "domestic", "international"];

#[derive(Debug, Clone, Serialize)]
pub struct Route {
    pub dest: String,
    pub distance_mi: f64,
    pub flights: i64,
}

/// The headline shares at one threshold, so the definition is visible in the answer.
#[derive(Debug, Clone, Serialize)]
pub struct ThresholdShare {
    pub threshold_mi: i64,
    pub passenger_flights_share: Option<f64>, // domestic, reporting passenger carriers, exact
    pub all_departures_share: Option<f64>,    // all carriers incl. cargo; see method
    pub method: String,
    pub passenger_service_share: Option<f64>, // all carriers, classes F and L; direct only
}

/// Departures performed from the airport in one population, counted route by route.
#[derive(Debug, Clone, Serialize)]
pub struct Population {
    pub population: String,
    pub departures: i64,
    pub long_haul_departures: i64,
    pub unknown_distance_departures: i64, // left out of the share
    pub share: Option<f64>,
    pub airport_level_departures: Option<i64>, // T-100 airport table, where definitions match
}

#[derive(Debug, Clone, Serialize)]
pub struct LongHaulShare {
    pub airport: String,
    pub threshold_mi: i64,
    pub domestic_flights: i64,
    pub domestic_long_haul_flights: i64,
    pub domestic_long_haul_share: Option<f64>,
    pub top_long_routes: Vec<Route>,
    pub all_carrier_departures: i64,
    pub international_departures: i64,
    pub international_avg_distance_mi: Option<f64>,
    pub combined_estimate_share: Option<f64>,
    pub passengers_per_departure: Option<f64>,
    pub period: String,
    pub method: String,
    pub all_departures_share: Option<f64>,
    pub passenger_service_share: Option<f64>,
    pub populations: Vec<Population>,
    pub by_definition: Vec<ThresholdShare>,
    pub route_source: Option<String>,
    pub fallback_reason: Option<String>,
    pub assumptions: Vec<String>,
    pub caveats: Vec<String>,
}

/// (service class, domestic, distance, departures)
type Cell<'a> = (&'a str, bool, f64, i64);
/// Route-level cells, or why there are none.
type Cells<'a> = Result<Vec<Cell<'a>>, String>;

/// Route-level departures for the airport over the T-100 window, or why there are none.
fn segment_cells<'a>(ctx: &'a Ctx, k: &Kpis) -> Cells<'a> {
    let end = ctx.kpis.t100_month;
    let window = |m: i32| m > end - 12 && m <= end;
    let segments = &ctx.snap.segments;
    if segments.is_empty() {
        return Err("the route-level T-100 table is not in the snapshot".into());
    }
    let mut months: Vec<i32> = segments.iter().map(|s| s.month).filter(|&m| window(m)).collect();
    months.sort_unstable();
    months.dedup();
    if months.len() != 12 {
        return Err(format!("the route-level T-100 table covers {} of the 12 months", months.len()));
    }
    let cells: Vec<Cell> = segments
        .iter()
        .filter(|s| s.origin == k.airport && window(s.month))
        .map(|s| (s.service_class.as_str(), s.domestic, s.distance_mi, s.departures))
        .collect();
    if cells.is_empty() && k.departures_t12m != 0 {
        return Err(format!("the route-level T-100 table has no records for {}", k.airport));
    }
    // A code change or a partial period shows up as a gap against the airport-level table.
    let total: i64 = cells.iter().map(|c| c.3).sum();
    if k.departures_t12m != 0 && (total as f64 / k.departures_t12m as f64 - 1.0).abs() > RECONCILE_TOLERANCE {
        return Err(format!(
            "route records cover {} of {} departures in the airport-level table (an airport \
             code change or a partial period)",
            commas(total),
            commas(k.departures_t12m)
        ));
    }
    Ok(cells)
}

fn populations(cells: &[Cell], threshold_mi: i64, airport_level: [Option<i64>; 5]) -> Vec<Population> {
    let keep = |i: usize, cls: &str, dom: bool| match i {
        0 => true,
        1 => matches!(cls, "F" | "L"),
        2 => matches!(cls, "G" | "P"),
        3 => dom,
        _ => !dom,
    };
    (0..POPULATIONS.len())
        .map(|i| {
            let mine = || cells.iter().filter(move |c| keep(i, c.0, c.1));
            let departures: i64 = mine().map(|c| c.3).sum();
            let unknown: i64 = mine().filter(|c| c.2.is_nan()).map(|c| c.3).sum();
            let long: i64 = mine().filter(|c| c.2 >= threshold_mi as f64).map(|c| c.3).sum();
            Population {
                population: POPULATIONS[i].into(),
                departures,
                long_haul_departures: long,
                unknown_distance_departures: unknown,
                share: (departures != unknown).then(|| long as f64 / (departures - unknown) as f64),
                airport_level_departures: airport_level[i],
            }
        })
        .collect()
}

/// The five longest domestic routes (On-Time), by mean distance per destination.
fn top_routes(ontime: &[&OntimeRoute]) -> Vec<Route> {
    let mut by_dest: BTreeMap<&str, (f64, f64, i64)> = BTreeMap::new();
    for r in ontime {
        let e = by_dest.entry(r.dest.as_str()).or_default();
        *e = (e.0 + r.distance_mi, e.1 + 1.0, e.2 + r.flights);
    }
    let mut routes: Vec<Route> = by_dest
        .into_iter()
        .map(|(dest, (sum, n, flights))| Route { dest: dest.into(), distance_mi: sum / n, flights })
        .collect();
    routes.sort_by(|a, b| b.distance_mi.total_cmp(&a.distance_mi));
    routes.truncate(5);
    routes
}

/// (assumptions, caveats) for the direct count, or for the estimate when there is none.
fn notes(threshold_mi: i64, cells: &Cells, pops: &[Population]) -> (Vec<String>, Vec<String>) {
    let mut assumptions =
        vec![format!("Long-haul means a stage length of at least {} statute miles.", commas(threshold_mi))];
    let mut caveats = vec![
        "The domestic share is exact for reporting passenger carriers; smaller and cargo carriers \
         are not in On-Time."
            .to_string(),
    ];
    let cargo = "T-100 departures include all-cargo flights; a low passengers-per-departure figure \
                 means many departures are freighters.";
    match cells {
        Ok(_) => {
            let diffs: Vec<String> = pops
                .iter()
                .filter_map(|p| {
                    let d = p.departures - p.airport_level_departures?;
                    Some(format!("{} {}{}", p.population, if d >= 0 { "+" } else { "" }, commas(d)))
                })
                .collect();
            caveats.extend([
                "Passenger service (T-100) also counts regional and commuter carriers that On-Time \
                 does not cover, and the two use windows one month apart, so its share can differ \
                 from the domestic passenger-flight share."
                    .into(),
                cargo.into(),
                "All-departures share counted route by route from T-100 Segment (All Carriers): \
                 departures performed on segments of at least the threshold over all departures \
                 performed, all US and foreign carriers, domestic and international, every service \
                 class. Passenger service means classes F and L; cargo service G and P."
                    .into(),
                "combined_estimate_share is the earlier estimate, kept only for comparison; the \
                 direct count supersedes it."
                    .into(),
                format!("Route-level minus airport-level T-100 departures: {}.", diffs.join("; ")),
            ]);
        }
        Err(reason) => {
            assumptions.push(
                "Estimate: international departures count as long-haul only if their average \
                 distance does, and the domestic long-haul share of reporting passenger carriers \
                 is applied to all domestic departures, cargo included."
                    .into(),
            );
            caveats.extend([
                "The all-departures figure is an estimate built from an average distance.".into(),
                cargo.into(),
                format!("No direct count: {reason}; the all-departures share is the estimate."),
            ]);
        }
    }
    (assumptions, caveats)
}

pub fn long_haul_share(ctx: &Ctx, airport: &str, threshold_mi: i64) -> Option<LongHaulShare> {
    let k = ctx.kpis.get(airport)?;
    let ontime: Vec<_> =
        ctx.snap.ontime.iter().filter(|r| r.origin == k.airport && r.month > ctx.kpis.ontime_month - 12).collect();
    let domestic_flights: i64 = ontime.iter().map(|r| r.flights).sum();
    let dom_long = |t: i64| ontime.iter().filter(|r| r.distance_mi >= t as f64).map(|r| r.flights).sum::<i64>();
    let dom_share = |t: i64| (domestic_flights != 0).then(|| dom_long(t) as f64 / domestic_flights as f64);

    let t100 = ctx.snap.t100.iter().filter(|r| r.airport == k.airport && r.month > ctx.kpis.t100_month - 12);
    let (mut intl_deps, mut weighted, mut with_dist) = (0i64, 0.0, 0i64);
    for r in t100 {
        intl_deps += r.intl_departures;
        if let Some(d) = r.intl_avg_distance_mi.filter(|d| *d > 0.0) {
            weighted += d * r.intl_departures as f64;
            with_dist += r.intl_departures;
        }
    }
    let intl_dist = (with_dist != 0).then(|| weighted / with_dist as f64);
    // Estimate over all-carrier departures: the domestic long-haul share applied to domestic
    // departures, plus international departures only when their average distance qualifies.
    let domestic_deps = k.departures_t12m - intl_deps;
    let combined = |t: i64| {
        let intl_long = if intl_dist.is_some_and(|d| d >= t as f64) { intl_deps } else { 0 };
        dom_share(t)
            .filter(|_| k.departures_t12m != 0)
            .map(|s| (s * domestic_deps as f64 + intl_long as f64) / k.departures_t12m as f64)
    };

    let cells = segment_cells(ctx, k);
    // Reconciliation: the airport-level table splits only domestic and international.
    let level = [Some(k.departures_t12m), None, None, Some(domestic_deps), Some(intl_deps)];
    let pops = |t: i64| cells.as_ref().map(|c| populations(c, t, level)).unwrap_or_default();
    let method = if cells.is_ok() { DIRECT } else { FALLBACK };
    let at = |t: i64| {
        let p = pops(t);
        ThresholdShare {
            threshold_mi: t,
            passenger_flights_share: dom_share(t),
            all_departures_share: if cells.is_ok() { p[0].share } else { combined(t) },
            method: method.into(),
            passenger_service_share: p.get(1).and_then(|p| p.share),
        }
    };
    let head = at(threshold_mi);
    let mut by_definition = vec![head.clone()];
    for other in [DEFAULT_THRESHOLD_MI, ALTERNATIVE_THRESHOLD_MI] {
        if other != threshold_mi {
            by_definition.push(at(other));
        }
    }
    by_definition.sort_by_key(|t| -t.threshold_mi);
    let populations = pops(threshold_mi);
    let (assumptions, caveats) = notes(threshold_mi, &cells, &populations);
    let source = ctx.snap.sources.iter().find(|s| s.table == SEGMENTS).filter(|_| cells.is_ok());
    Some(LongHaulShare {
        airport: k.airport.clone(),
        threshold_mi,
        domestic_flights,
        domestic_long_haul_flights: dom_long(threshold_mi),
        domestic_long_haul_share: head.passenger_flights_share,
        top_long_routes: top_routes(&ontime),
        all_carrier_departures: k.departures_t12m,
        international_departures: intl_deps,
        international_avg_distance_mi: intl_dist,
        combined_estimate_share: combined(threshold_mi),
        passengers_per_departure: k.passengers_per_departure,
        period: format!("On-Time {}; T-100 {}", ctx.kpis.ontime_label(), ctx.kpis.t12m_label()),
        method: method.into(),
        all_departures_share: head.all_departures_share,
        passenger_service_share: head.passenger_service_share,
        populations,
        by_definition,
        route_source: source.map(|s| format!("{}, {}", s.title, s.coverage)),
        fallback_reason: cells.err(),
        assumptions,
        caveats,
    })
}

/// ` (4,000 km)` when the threshold is a round number of kilometres.
fn km_label(miles: i64) -> String {
    let exact = miles as f64 * 1.609344;
    let km = (exact / 100.0).round_ties_even() * 100.0;
    if (exact - km).abs() < 5.0 { format!(" ({} km)", commas(km as i64)) } else { String::new() }
}

pub fn render(l: &LongHaulShare) -> String {
    let p1 = |v| pct(v, 1);
    // One answer line carries all three shares, each with its denominator, because no single one
    // answers the question: all-cargo flights can dominate all departures, while a passenger
    // terminal serves the passenger flights.
    let service = |share: Option<f64>, then: &str| {
        share.map(|s| format!("{} of passenger-service departures{then}", p1(Some(s)))).unwrap_or_default()
    };
    let mut lines = vec![
        format!("Long-haul departures from {} (>= {} mi; {})", l.airport, commas(l.threshold_mi), l.period),
        format!(
            "  Answer (state all three): {} of all departures incl. all-cargo flights; {}\
             {} of domestic passenger flights (reporting carriers)",
            p1(l.all_departures_share),
            service(l.passenger_service_share, "; "),
            p1(l.domestic_long_haul_share)
        ),
        format!(
            "  Domestic, reporting carriers: {} of {} flights = {}",
            commas(l.domestic_long_haul_flights),
            commas(l.domestic_flights),
            p1(l.domestic_long_haul_share)
        ),
        format!(
            "  All carriers incl. cargo (T-100): {} departures, {} international averaging {} mi",
            commas(l.all_carrier_departures),
            commas(l.international_departures),
            num(l.international_avg_distance_mi, 0)
        ),
        format!("  All departures: {}, {}", p1(l.all_departures_share), l.method)
            + &if l.method == DIRECT {
                format!("; the fallback estimate would give {}", p1(l.combined_estimate_share))
            } else {
                String::new()
            },
    ];
    lines.extend(l.populations.iter().map(|p| {
        format!(
            "    {}: {} of {} = {}",
            p.population,
            commas(p.long_haul_departures),
            commas(p.departures),
            p1(p.share)
        )
    }));
    lines.push("  The answer depends on the definition:".into());
    lines.extend(l.by_definition.iter().map(|t| {
        format!(
            "    >= {} mi{}: {} of domestic passenger flights, {}{} of all departures incl. cargo",
            commas(t.threshold_mi),
            km_label(t.threshold_mi),
            p1(t.passenger_flights_share),
            service(t.passenger_service_share, ", "),
            p1(t.all_departures_share)
        )
    }));
    lines.extend(l.route_source.iter().map(|s| format!("  Route data: {s}")));
    lines.push(format!("  Passengers per departure: {}", num(l.passengers_per_departure, 1)));
    let routes: Vec<String> = l
        .top_long_routes
        .iter()
        .map(|r| format!("{} {} mi ({})", r.dest, num(Some(r.distance_mi), 0), commas(r.flights)))
        .collect();
    lines.push(format!("  Longest domestic routes: {}", routes.join(", ")));
    lines.extend(l.assumptions.iter().map(|x| format!("Assumption: {x}")));
    lines.extend(l.caveats.iter().map(|x| format!("Caveat: {x}")));
    lines.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::data::test_ctx;

    const AIRPORTS: [&str; 5] = ["ANC", "LAX", "JFK", "HNL", "BOS"];

    /// (all, long-haul) departures from the airport's T-100 segment rows that pass `keep`.
    fn count(code: &str, threshold: f64, keep: impl Fn(&crate::model::T100Segment) -> bool) -> (i64, i64) {
        let ctx = test_ctx();
        let end = ctx.kpis.t100_month;
        let rows = ctx.snap.segments.iter().filter(|s| s.origin == code && s.month > end - 12 && s.month <= end);
        rows.filter(|s| keep(s)).fold((0, 0), |(all, long), s| {
            (all + s.departures, long + if s.distance_mi >= threshold { s.departures } else { 0 })
        })
    }

    #[test]
    fn share_is_long_haul_departures_over_all_departures_from_the_segment_rows() {
        for code in AIRPORTS {
            for threshold in [ALTERNATIVE_THRESHOLD_MI, DEFAULT_THRESHOLD_MI] {
                let l = long_haul_share(test_ctx(), code, threshold).expect(code);
                assert_eq!(l.method, DIRECT, "{code}");
                let (all, long) = count(code, threshold as f64, |_| true);
                let p = &l.populations[0];
                assert_eq!((p.departures, p.long_haul_departures, p.unknown_distance_departures), (all, long, 0));
                let share = l.all_departures_share.expect("share");
                assert!((share - long as f64 / all as f64).abs() < 1e-12, "{code} at {threshold}");
                // The route-level total reconciles with the airport-level table.
                let gap = (all as f64 / l.all_carrier_departures as f64 - 1.0).abs();
                assert!(gap <= RECONCILE_TOLERANCE, "{code}: {gap}");
                // The domestic passenger-flight share is its own ratio, from On-Time.
                let domestic = l.domestic_long_haul_flights as f64 / l.domestic_flights as f64;
                assert!((l.domestic_long_haul_share.expect("domestic") - domestic).abs() < 1e-12);
            }
        }
    }

    #[test]
    fn populations_partition_the_departures() {
        for code in AIRPORTS {
            let l = long_haul_share(test_ctx(), code, DEFAULT_THRESHOLD_MI).expect(code);
            let pair = |i: usize| (l.populations[i].departures, l.populations[i].long_haul_departures);
            let (all, passenger, cargo, domestic, international) = (pair(0), pair(1), pair(2), pair(3), pair(4));
            // Domestic and international split every departure exactly.
            assert_eq!((domestic.0 + international.0, domestic.1 + international.1), all, "{code}");
            // Passenger and cargo service split it too, apart from any other service class.
            let other = count(code, 3000.0, |s| !matches!(s.service_class.as_str(), "F" | "L" | "G" | "P"));
            assert_eq!((passenger.0 + cargo.0 + other.0, passenger.1 + cargo.1 + other.1), all, "{code}");
            assert_eq!(passenger, count(code, 3000.0, |s| matches!(s.service_class.as_str(), "F" | "L")), "{code}");
            assert_eq!(international, count(code, 3000.0, |s| !s.domestic), "{code}");
            for p in &l.populations {
                assert!(p.long_haul_departures <= p.departures && p.share.is_none_or(|s| (0.0..=1.0).contains(&s)));
            }
        }
    }

    #[test]
    fn a_lower_threshold_never_lowers_the_share() {
        for code in AIRPORTS {
            let l = long_haul_share(test_ctx(), code, DEFAULT_THRESHOLD_MI).expect(code);
            let thresholds: Vec<i64> = l.by_definition.iter().map(|t| t.threshold_mi).collect();
            assert_eq!(thresholds, [DEFAULT_THRESHOLD_MI, ALTERNATIVE_THRESHOLD_MI]);
            let (strict, loose) = (&l.by_definition[0], &l.by_definition[1]);
            assert!(loose.all_departures_share >= strict.all_departures_share, "{code}");
            assert!(loose.passenger_service_share >= strict.passenger_service_share, "{code}");
            assert!(loose.passenger_flights_share >= strict.passenger_flights_share, "{code}");
            let wide = long_haul_share(test_ctx(), code, ALTERNATIVE_THRESHOLD_MI).expect(code);
            for (a, b) in wide.populations.iter().zip(&l.populations) {
                assert!(a.long_haul_departures >= b.long_haul_departures && a.departures == b.departures, "{code}");
            }
            // No route is 20,000 miles long.
            assert_eq!(long_haul_share(test_ctx(), code, 20_000).expect(code).all_departures_share, Some(0.0));
        }
    }
}
