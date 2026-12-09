//! KPI table: trailing-twelve-month KPIs per airport and their national percentiles.
use std::collections::HashMap;

use crate::model::{KpiTable, Kpis, Snapshot, month_label};

pub const UNIVERSE_MIN_PASSENGERS: i64 = 100_000;

#[derive(Default)]
struct Traffic {
    pax: i64,
    prior: i64,
    prior_months: u32,
    pax_2019: i64,
    seats: i64,
    deps: i64,
    intl: i64,
    distance_x_deps: f64,
    deps_with_distance: i64,
}

#[derive(Default)]
struct Ops {
    flights: i64,
    cancelled: i64,
    taxi_sum: f64,
    taxi_n: i64,
    delay_sum: f64,
    delay_n: i64,
    delayed_15: i64,
}

/// `n / d`, None when the denominator is zero (as SQL `nullif`).
fn ratio(n: f64, d: f64) -> Option<f64> {
    (d != 0.0).then(|| n / d)
}

impl KpiTable {
    pub fn build(snap: &Snapshot) -> KpiTable {
        let t100_month = snap.t100.iter().map(|r| r.month).max().unwrap_or(0);
        let ontime_month = snap.ontime.iter().map(|r| r.month).max().unwrap_or(0);

        let mut traffic: HashMap<&str, Traffic> = HashMap::new();
        for r in &snap.t100 {
            let t = traffic.entry(&r.airport).or_default();
            if r.month > t100_month - 12 {
                t.pax += r.passengers;
                t.seats += r.seats;
                t.deps += r.departures;
                t.intl += r.intl_departures;
                // Months with no recorded distance are left out of both sides of the average.
                if let Some(d) = r.avg_distance_mi.filter(|d| *d > 0.0) {
                    t.distance_x_deps += d * r.departures as f64;
                    t.deps_with_distance += r.departures;
                }
            } else if r.month > t100_month - 24 {
                t.prior += r.passengers;
                t.prior_months += 1;
            }
            if r.month.div_euclid(12) == 2019 {
                t.pax_2019 += r.passengers;
            }
        }

        let mut runways: HashMap<&str, (i64, i64)> = HashMap::new(); // (hard, total)
        for r in &snap.runways {
            let e = runways.entry(&r.airport).or_default();
            e.0 += i64::from(r.hard_surface);
            e.1 += 1;
        }

        let mut ops: HashMap<&str, Ops> = HashMap::new();
        for r in snap.ontime.iter().filter(|r| r.month > ontime_month - 12) {
            let o = ops.entry(&r.origin).or_default();
            o.flights += r.flights;
            o.cancelled += r.cancelled;
            o.taxi_sum += r.taxi_out_min_sum;
            o.taxi_n += r.taxi_out_n;
            o.delay_sum += r.dep_delay_min_sum;
            o.delay_n += r.dep_delay_n;
            o.delayed_15 += r.dep_delayed_15;
        }

        // National fare-vs-distance curve by least squares: ln(fare) = a + b * ln(distance).
        let priced = || snap.airfare.iter().filter(|m| m.avg_fare_usd > 0.0 && m.distance_mi > 0.0);
        let n = priced().count() as f64;
        let mean_x = priced().map(|m| m.distance_mi.ln()).sum::<f64>() / n;
        let mean_y = priced().map(|m| m.avg_fare_usd.ln()).sum::<f64>() / n;
        let sxy: f64 = priced().map(|m| (m.distance_mi.ln() - mean_x) * (m.avg_fare_usd.ln() - mean_y)).sum();
        let sxx: f64 = priced().map(|m| (m.distance_mi.ln() - mean_x).powi(2)).sum();
        let b = sxy / sxx;
        let a = mean_y - b * mean_x;
        let mut fares: HashMap<&str, (f64, f64, i64)> = HashMap::new(); // (weighted ratio, weight, markets)
        for m in priced() {
            let relative = m.passengers_per_day * m.avg_fare_usd / (a + b * m.distance_mi.ln()).exp();
            for end in [&m.airport_1, &m.airport_2] {
                let f = fares.entry(end).or_default();
                f.0 += relative;
                f.1 += m.passengers_per_day;
                f.2 += 1;
            }
        }

        let hubs: HashMap<&str, &Option<String>> =
            snap.boardings.iter().map(|b| (b.airport.as_str(), &b.hub_class)).collect();
        let mut rows = HashMap::new();
        for ap in &snap.airports {
            let code = ap.airport.as_str();
            let Some(t) = traffic.get(code).filter(|t| t.pax > 0) else {
                continue;
            };
            let (pax, seats, deps) = (t.pax as f64, t.seats as f64, t.deps as f64);
            let prior = (t.prior != 0 && t.prior_months == 12).then_some(t.prior);
            let pax_2019 = (t.pax_2019 != 0).then_some(t.pax_2019);
            let rwy = runways.get(code).map(|&(hard, total)| if hard == 0 { total } else { hard });
            let o = ops.get(code);
            let fare = fares.get(code);
            let kpis = Kpis {
                airport: ap.airport.clone(),
                name: ap.name.clone(),
                city: ap.city.clone(),
                state: ap.state.clone(),
                hub_class: hubs.get(code).and_then(|h| (*h).clone()),
                passengers_t12m: t.pax,
                passengers_prior_t12m: prior,
                passengers_2019: pax_2019,
                growth_yoy: prior.map(|p| pax / p as f64 - 1.0),
                vs_2019: pax_2019.map(|p| pax / p as f64 - 1.0),
                seats_t12m: t.seats,
                load_factor: ratio(pax, seats),
                departures_t12m: t.deps,
                seats_per_departure: ratio(seats, deps),
                passengers_per_departure: ratio(pax, deps),
                intl_departure_share: ratio(t.intl as f64, deps),
                avg_distance_mi: ratio(t.distance_x_deps, t.deps_with_distance as f64),
                runways: rwy,
                departures_per_runway: rwy.and_then(|r| ratio(deps, r as f64)),
                ontime_flights_t12m: o.map(|o| o.flights),
                taxi_out_min: o.and_then(|o| ratio(o.taxi_sum, o.taxi_n as f64)),
                dep_delay_min: o.and_then(|o| ratio(o.delay_sum, o.delay_n as f64)),
                delayed_15_share: o.and_then(|o| ratio(o.delayed_15 as f64, o.delay_n as f64)),
                cancelled_share: o.and_then(|o| ratio(o.cancelled as f64, o.flights as f64)),
                fare_premium: fare.and_then(|f| ratio(f.0, f.1)).map(|r| r - 1.0),
                fare_markets: fare.map(|f| f.2),
            };
            rows.insert(ap.airport.clone(), kpis);
        }
        let mut universe: Vec<String> =
            rows.values().filter(|k| k.passengers_t12m >= UNIVERSE_MIN_PASSENGERS).map(|k| k.airport.clone()).collect();
        universe.sort();
        KpiTable { rows, universe, t100_month, ontime_month }
    }

    pub fn get(&self, airport: &str) -> Option<&Kpis> {
        self.rows.get(&airport.to_uppercase())
    }

    /// Share of the universe below `value` (ties count half), 0..1; `metric` is a Kpis field name.
    pub fn percentile(&self, metric: &str, value: Option<f64>) -> Option<f64> {
        let value = value.filter(|v| !v.is_nan())?;
        let peers: Vec<f64> = self.universe.iter().filter_map(|a| Self::metric(&self.rows[a], metric)).collect();
        percentile_of(&peers, value)
    }

    /// Numeric KPI by field name (e.g. "load_factor"), None when missing.
    pub fn metric(k: &Kpis, metric: &str) -> Option<f64> {
        let int = |v: Option<i64>| v.map(|v| v as f64);
        match metric {
            "passengers_t12m" => Some(k.passengers_t12m as f64),
            "passengers_prior_t12m" => int(k.passengers_prior_t12m),
            "passengers_2019" => int(k.passengers_2019),
            "growth_yoy" => k.growth_yoy,
            "vs_2019" => k.vs_2019,
            "seats_t12m" => Some(k.seats_t12m as f64),
            "load_factor" => k.load_factor,
            "departures_t12m" => Some(k.departures_t12m as f64),
            "seats_per_departure" => k.seats_per_departure,
            "passengers_per_departure" => k.passengers_per_departure,
            "intl_departure_share" => k.intl_departure_share,
            "avg_distance_mi" => k.avg_distance_mi,
            "runways" => int(k.runways),
            "departures_per_runway" => k.departures_per_runway,
            "ontime_flights_t12m" => int(k.ontime_flights_t12m),
            "taxi_out_min" => k.taxi_out_min,
            "dep_delay_min" => k.dep_delay_min,
            "delayed_15_share" => k.delayed_15_share,
            "cancelled_share" => k.cancelled_share,
            "fare_premium" => k.fare_premium,
            "fare_markets" => int(k.fare_markets),
            _ => None,
        }
    }

    pub fn t12m_label(&self) -> String {
        format!("{} to {}", month_label(self.t100_month - 11), month_label(self.t100_month))
    }

    pub fn ontime_label(&self) -> String {
        format!("{} to {}", month_label(self.ontime_month - 11), month_label(self.ontime_month))
    }
}

/// `(below + 0.5 * equal) / n`; None without peers.
pub(crate) fn percentile_of(peers: &[f64], value: f64) -> Option<f64> {
    let below = peers.iter().filter(|v| **v < value).count() as f64;
    let equal = peers.iter().filter(|v| **v == value).count() as f64;
    (!peers.is_empty()).then(|| (below + 0.5 * equal) / peers.len() as f64)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn close(got: Option<f64>, want: f64) -> bool {
        got.is_some_and(|g| (g - want).abs() <= 1e-12 * want.abs().max(1.0))
    }

    /// Reference values computed independently with SQL (DuckDB) over the same snapshot.
    #[test]
    fn kpis_match_reference_values() {
        let t = &crate::data::test_ctx().kpis;
        assert_eq!((t.rows.len(), t.universe.len()), (1052, 228));
        assert_eq!((t.t12m_label().as_str(), t.ontime_label().as_str()), ("2025-09 to 2026-08", "2025-10 to 2026-09"));
        // (airport, pax, load factor, growth, deps/runway, taxi out, delayed 15, fare premium,
        //  percentiles of load factor, growth, taxi out)
        type Row = (&'static str, i64, f64, f64, f64, f64, f64, Option<f64>, [f64; 3]);
        let expected: [Row; 7] = [
            (
                "SFO",
                26498215,
                0.8165491645168663,
                0.0032904084163032365,
                47690.75,
                23.631993408433964,
                0.2621144184538923,
                Some(0.09338471173785279),
                [0.8706140350877193, 0.48026315789473684, 0.9711111111111111],
            ),
            (
                "ANC",
                2794005,
                0.7319291879425229,
                0.0280131235169907,
                29235.0,
                14.519562284515064,
                0.16901408450704225,
                None,
                [0.1425438596491228, 0.6732456140350878, 0.17555555555555555],
            ),
            (
                "BOS",
                20984982,
                0.8101801022067109,
                -0.01874963673598773,
                38139.6,
                21.67592016977856,
                0.2437951617970468,
                Some(-0.03002431830759178),
                [0.8092105263157895, 0.28289473684210525, 0.9133333333333333],
            ),
            (
                "LAX",
                35936676,
                0.8194834172773435,
                -0.03873779573583802,
                66705.0,
                18.29428900409103,
                0.2100508217419444,
                Some(0.018887412969005757),
                [0.8881578947368421, 0.13815789473684212, 0.6688888888888889],
            ),
            (
                "SNA",
                5504528,
                0.7930526949103118,
                0.013587098627443117,
                25723.5,
                16.137323313651816,
                0.21024391334480985,
                Some(0.06371320853225937),
                [0.6513157894736842, 0.5986842105263158, 0.3711111111111111],
            ),
            (
                "PWM",
                1280974,
                0.8167190435840986,
                -0.0012358105942884556,
                7467.0,
                16.837294850028297,
                0.1923113163101856,
                Some(0.046236472598848666),
                [0.875, 0.4276315789473684, 0.4866666666666667],
            ),
            (
                "ORH",
                115969,
                0.7190359862106595,
                0.0954630040712996,
                707.5,
                16.18032786885246,
                0.2484237074401009,
                None,
                [0.10307017543859649, 0.9013157894736842, 0.37555555555555553],
            ),
        ];
        for (code, pax, lf, growth, dpr, taxi, d15, premium, pct) in expected {
            let k = t.get(&code.to_lowercase()).unwrap();
            assert_eq!(k.passengers_t12m, pax, "{code}");
            assert_eq!(k.load_factor, Some(lf), "{code}");
            assert_eq!(k.growth_yoy, Some(growth), "{code}");
            assert_eq!(k.departures_per_runway, Some(dpr), "{code}");
            assert!(close(k.taxi_out_min, taxi), "{code} taxi {:?}", k.taxi_out_min);
            assert_eq!(k.delayed_15_share, Some(d15), "{code}");
            match premium {
                Some(p) => assert!(close(k.fare_premium, p), "{code} premium {:?}", k.fare_premium),
                None => assert_eq!((k.fare_premium, k.fare_markets), (None, None), "{code}"),
            }
            for (metric, want) in ["load_factor", "growth_yoy", "taxi_out_min"].into_iter().zip(pct) {
                assert_eq!(t.percentile(metric, KpiTable::metric(k, metric)), Some(want), "{code} {metric}");
            }
        }
        let sfo = t.get("SFO").unwrap();
        assert_eq!(
            (sfo.passengers_prior_t12m, sfo.passengers_2019, sfo.seats_t12m),
            (Some(26411311), Some(27877799), 32451463)
        );
        assert_eq!(
            (sfo.departures_t12m, sfo.runways, sfo.ontime_flights_t12m, sfo.fare_markets),
            (190763, Some(4), Some(149558), Some(253))
        );
        assert_eq!((sfo.hub_class.as_deref(), sfo.city.as_deref()), (Some("large"), Some("San Francisco")));
        assert_eq!(sfo.vs_2019, Some(-0.04948683359113104));
        assert_eq!(sfo.intl_departure_share, Some(0.19735483296027007));
        assert_eq!(sfo.cancelled_share, Some(0.010123162920071142));
        assert!(close(sfo.avg_distance_mi, 1890.2124783107836) && close(sfo.dep_delay_min, 19.141834584841444));
        assert_eq!(t.percentile("fare_premium", sfo.fare_premium), Some(0.8715277777777778));
        assert_eq!(t.percentile("departures_per_runway", sfo.departures_per_runway), Some(0.918859649122807));
        assert_eq!(t.percentile("load_factor", None), None);
        assert_eq!(t.percentile("load_factor", Some(f64::NAN)), None);
        assert_eq!(t.percentile("fare_premium", Some(0.0)).map(|p| p > 0.0 && p < 1.0), Some(true));
    }
}
