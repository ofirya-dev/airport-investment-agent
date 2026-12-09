//! Capacity headroom deficit, the measurable proxy for unmet demand.
//!
//! Rejected demand cannot be observed in public data, so it is not estimated. What is measured
//! is capacity headroom: per month, the seats needed to carry that month's passengers at an
//! assumed target load factor minus seats flown, positive deficits summed over twelve months.
//! A deficit says flights ran fuller than the target; it does not say anyone was turned away.
use serde::Serialize;

use crate::brief::{commas, num, pct};
use crate::model::{Ctx, KpiTable, month_label};

pub const DEFAULT_TARGET_LOAD_FACTOR: f64 = 0.85;
/// The deficit depends heavily on the assumed target, so every answer carries it at these too.
pub const SENSITIVITY_TARGETS: [f64; 3] = [0.80, 0.85, 0.90];
pub const MEASURE: &str = "capacity headroom deficit: seats needed to carry observed passengers \
    at the target load factor, minus seats flown, summed over months above the target; not \
    rejected demand";
pub const GATES_NOTE: &str = "Gate counts are supporting evidence only and do not change the \
    score, rank, feasibility status, terminal-fit order or payback. Passengers per gate = T-100 \
    passengers (enplanements) in the trailing twelve months / the sourced gate count: throughput \
    per gate, not measured gate utilisation, terminal capacity or an expansion requirement. \
    Compare it only between airports with the same gate basis (contact gates vs all passenger \
    gates; 'unspecified' is not comparable). An airport without a sourced count is \"not \
    checked\", never zero.";

/// (signal = Kpis field, definition, reading at or above p75, reading at or below p25)
const EVIDENCE: [(&str, &str, &str, &str); 5] = [
    (
        "load_factor",
        "share of seats filled, trailing twelve months (T-100)",
        "planes fuller than at most US airports",
        "planes emptier than at most US airports",
    ),
    (
        "fare_premium",
        "fare relative to the national fare-for-distance curve, minus 1 (DOT)",
        "fares well above the distance norm: consistent with constrained supply",
        "fares below the distance norm: little sign of scarcity",
    ),
    (
        "taxi_out_min",
        "average taxi-out time in minutes, domestic flights (On-Time)",
        "long taxi-out times: a possible airfield constraint, not proof of runway saturation",
        "short taxi-out times: no sign of an airfield constraint in this measure",
    ),
    (
        "delayed_15_share",
        "share of departures 15 or more minutes late, domestic flights (On-Time)",
        "frequent delays: consistent with a schedule near its limits; causes are not identified",
        "few delays",
    ),
    (
        "growth_yoy",
        "passengers in the trailing twelve months vs the twelve before (T-100)",
        "demand growing faster than at most airports",
        "demand growing slower than at most airports",
    ),
];

#[derive(Debug, Clone, Serialize)]
pub struct MonthLoad {
    pub month: String,
    pub passengers: i64,
    pub seats: i64,
    pub load_factor: f64,
    pub seat_shortfall: i64,
}

/// The headroom deficit at one assumed target load factor.
#[derive(Debug, Clone, Serialize)]
pub struct TargetSensitivity {
    pub target_load_factor: f64,
    pub months_above_target: i64,
    pub seat_shortfall_t12m: i64,
    pub extra_departures_t12m: Option<i64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Evidence {
    pub signal: String,
    pub definition: String,
    pub value: Option<f64>,
    pub percentile: Option<f64>,
    pub reading: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct UnmetDemand {
    pub airport: String,
    pub name: String,
    pub measure: String,
    pub target_load_factor: f64,
    pub load_factor_t12m: Option<f64>,
    pub seat_shortfall_t12m: i64,
    pub months_above_target: i64,
    pub months_covered: usize,
    pub extra_departures_t12m: Option<i64>,
    pub seats_per_departure: Option<f64>,
    /// (target load factor, seat shortfall)
    pub target_sensitivity: Vec<(f64, i64)>,
    pub sensitivity: Vec<TargetSensitivity>,
    pub months: Vec<MonthLoad>,
    pub evidence: Vec<Evidence>,
    pub binding_constraints: Vec<String>,
    pub gate_evidence: Option<String>,
    pub gates_note: String,
    pub period: String,
    pub assumptions: Vec<String>,
    pub caveats: Vec<String>,
}

/// One evidence line for the sourced gate count, None when not checked.
pub fn gate_line(ctx: &Ctx, airport: &str, passengers_t12m: i64) -> Option<String> {
    let g = ctx.refs.gates_for(airport)?;
    let per_gate = (passengers_t12m as f64 / g.gates as f64).round_ties_even();
    Some(format!(
        "{} gates ({} basis: {}) {}; {} T12M passengers per gate. Limitations: {} (source: {}, checked {})",
        g.gates,
        g.basis,
        g.definition,
        g.effective,
        commas(per_gate as i64),
        g.limitations,
        g.source_url,
        g.checked
    ))
}

fn deficit(passengers: i64, seats: i64, target: f64) -> i64 {
    ((passengers as f64 / target - seats as f64).round_ties_even() as i64).max(0)
}

pub fn unmet_demand(ctx: &Ctx, airport: &str, target_load_factor: f64) -> Option<UnmetDemand> {
    let k = ctx.kpis.get(airport)?;
    let end = ctx.kpis.t100_month;
    let mut rows: Vec<_> = ctx
        .snap
        .t100
        .iter()
        .filter(|r| r.airport == k.airport && r.month > end - 12 && r.month <= end && r.seats > 0)
        .collect();
    rows.sort_by_key(|r| r.month);
    let months: Vec<MonthLoad> = rows
        .iter()
        .map(|r| MonthLoad {
            month: month_label(r.month),
            passengers: r.passengers,
            seats: r.seats,
            load_factor: r.passengers as f64 / r.seats as f64,
            seat_shortfall: deficit(r.passengers, r.seats, target_load_factor),
        })
        .collect();
    let spd = k.seats_per_departure.filter(|s| *s != 0.0);
    let departures = |seats: i64| spd.map(|s| (seats as f64 / s).round_ties_even() as i64);
    let at = |target: f64| {
        let seats = months.iter().map(|m| deficit(m.passengers, m.seats, target)).sum();
        TargetSensitivity {
            target_load_factor: target,
            months_above_target: months.iter().filter(|m| m.load_factor > target).count() as i64,
            seat_shortfall_t12m: seats,
            extra_departures_t12m: departures(seats),
        }
    };
    let mut targets = SENSITIVITY_TARGETS.to_vec();
    if !targets.contains(&target_load_factor) {
        targets.push(target_load_factor);
        targets.sort_by(f64::total_cmp);
    }
    let sensitivity: Vec<TargetSensitivity> = targets.into_iter().map(at).collect();
    let head = at(target_load_factor);
    let evidence = EVIDENCE
        .iter()
        .map(|(signal, definition, high, low)| {
            let value = KpiTable::metric(k, signal);
            let percentile = ctx.kpis.percentile(signal, value);
            let reading = match percentile {
                None => "not available",
                Some(p) if p >= 0.75 => high,
                Some(p) if p <= 0.25 => low,
                Some(_) => "within the normal range",
            };
            Evidence {
                signal: signal.to_string(),
                definition: definition.to_string(),
                value,
                percentile,
                reading: reading.into(),
            }
        })
        .collect();
    let mut caveats = vec![
        "Actual rejected demand is unknown: the headroom deficit measures how full flights ran \
         against the target, not travellers turned away. It is not a lower bound of rejected \
         demand, and adding the equivalent departures would not necessarily add passengers."
            .to_string(),
        "High fares, long taxi-out times and delays are consistent with constrained supply but do \
         not establish which constraint (gates, runways, airline choices) binds."
            .into(),
        "All-cargo flights carry no seats, so they do not distort the load factor, but they do \
         inflate departure counts."
            .into(),
    ];
    if months.len() < 12 {
        caveats.push(format!(
            "Only {} of 12 months have seat data; missing months are unknown, not zero, so the \
             deficit covers the reported months only.",
            months.len()
        ));
    }
    Some(UnmetDemand {
        airport: k.airport.clone(),
        name: k.name.clone(),
        measure: MEASURE.into(),
        target_load_factor,
        load_factor_t12m: k.load_factor,
        seat_shortfall_t12m: head.seat_shortfall_t12m,
        months_above_target: head.months_above_target,
        months_covered: months.len(),
        extra_departures_t12m: head.extra_departures_t12m,
        seats_per_departure: k.seats_per_departure,
        target_sensitivity: sensitivity.iter().map(|t| (t.target_load_factor, t.seat_shortfall_t12m)).collect(),
        sensitivity,
        months,
        evidence,
        binding_constraints: crate::congestion::limit_lines(ctx, &k.airport),
        gate_evidence: gate_line(ctx, &k.airport, k.passengers_t12m),
        gates_note: GATES_NOTE.into(),
        period: format!("T-100 {}; On-Time {}", ctx.kpis.t12m_label(), ctx.kpis.ontime_label()),
        assumptions: vec![
            format!(
                "A load factor of {} is an assumed target, not a measured ceiling: flights above \
                 it are counted as capacity pressure.",
                pct(Some(target_load_factor), 0)
            ),
            "Equivalent departures use the airport's current average seats per departure.".into(),
        ],
        caveats,
    })
}

pub fn render(_ctx: &Ctx, u: &UnmetDemand) -> String {
    let n = u.months.len();
    let mut lines = vec![
        format!("Capacity pressure (unmet-demand proxy) at {} {} ({})", u.airport, u.name, u.period),
        format!(
            "  T12M load factor {} vs target {}; {} of {n} months above target",
            pct(u.load_factor_t12m, 1),
            pct(Some(u.target_load_factor), 0),
            u.months_above_target
        ),
        "  Why (national percentiles):".into(),
    ];
    lines.extend(u.evidence.iter().map(|e| {
        format!("    {:<18} {:>9}  percentile {:>4}  {}", e.signal, num(e.value, 3), pct(e.percentile, 0), e.reading)
    }));
    lines.extend(u.binding_constraints.iter().map(|x| format!("    sourced limit: {x}")));
    if let Some(g) = &u.gate_evidence {
        lines.extend([format!("    gates: {g}"), format!("    {}", u.gates_note)]);
    }
    lines.extend([
        format!(
            "  Capacity headroom deficit: {} seats = about {} equivalent departures at {} seats each",
            commas(u.seat_shortfall_t12m),
            commas(u.extra_departures_t12m.unwrap_or(0)),
            num(u.seats_per_departure, 0)
        ),
        "  The deficit depends on the assumed target:".into(),
    ]);
    lines.extend(u.sensitivity.iter().map(|t| {
        format!(
            "    target {}: {} seats (about {} departures), above it in {} of {n} months",
            pct(Some(t.target_load_factor), 0),
            commas(t.seat_shortfall_t12m),
            commas(t.extra_departures_t12m.unwrap_or(0)),
            t.months_above_target
        )
    }));
    lines.extend(u.assumptions.iter().map(|x| format!("Assumption: {x}")));
    lines.extend(u.caveats.iter().map(|x| format!("Caveat: {x}")));
    lines.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::data::test_ctx;

    /// (passengers, seats) per month for the airport's trailing twelve T-100 months.
    fn months(code: &str) -> Vec<(i64, i64)> {
        let ctx = test_ctx();
        let end = ctx.kpis.t100_month;
        let rows = ctx.snap.t100.iter().filter(|r| r.airport == code && r.month > end - 12 && r.month <= end);
        rows.filter(|r| r.seats > 0).map(|r| (r.passengers, r.seats)).collect()
    }

    #[test]
    fn deficit_equals_a_hand_count_over_the_monthly_rows() {
        for code in ["SFO", "LAX", "BOS", "PWM"] {
            let rows = months(code);
            assert_eq!(rows.len(), 12, "{code}");
            for target in [0.80, 0.85, 0.90] {
                // Seats needed at the target minus seats flown, whole seats (a half seat rounds to
                // the even number), months above the target only.
                let need = |&(p, s): &(i64, i64)| (p as f64 / target - s as f64).round_ties_even().max(0.0);
                let by_hand: f64 = rows.iter().map(need).sum();
                let above = rows.iter().filter(|&&(p, s)| p as f64 / s as f64 > target).count() as i64;
                let u = unmet_demand(test_ctx(), code, target).expect(code);
                assert_eq!(u.seat_shortfall_t12m, by_hand as i64, "{code} at {target}");
                assert_eq!((u.months_above_target, u.months_covered), (above, 12), "{code} at {target}");
                assert_eq!(u.months.iter().map(|m| m.seat_shortfall).sum::<i64>(), u.seat_shortfall_t12m);
                // Equivalent departures = the deficit at the airport's average seats per departure.
                let per_departure = u.seats_per_departure.expect("seats per departure");
                let departures = u.extra_departures_t12m.expect("departures") as f64;
                assert!((departures - u.seat_shortfall_t12m as f64 / per_departure).abs() <= 0.5);
            }
        }
    }

    #[test]
    fn deficit_falls_as_the_target_rises() {
        for code in ["SFO", "LAX", "SNA", "ANC"] {
            let at = |target: f64| unmet_demand(test_ctx(), code, target).expect(code);
            let runs: Vec<UnmetDemand> = (0..=10).map(|i| at(0.70 + 0.025 * i as f64)).collect();
            for pair in runs.windows(2) {
                assert!(pair[0].seat_shortfall_t12m >= pair[1].seat_shortfall_t12m, "{code}");
                assert!(pair[0].months_above_target >= pair[1].months_above_target, "{code}");
            }
            for u in &runs {
                assert_eq!(
                    u.months_above_target == 0,
                    u.seat_shortfall_t12m == 0,
                    "{code}: no month above, no deficit"
                );
                assert!(u.months_above_target as usize <= u.months_covered);
            }
            // A target of 100% can never be exceeded: passengers never outnumber seats.
            assert_eq!(at(1.0).seat_shortfall_t12m, 0, "{code}");
        }
    }

    #[test]
    fn sensitivity_carries_the_standard_targets_and_the_one_asked_for() {
        let u = unmet_demand(test_ctx(), "SFO", 0.82).expect("SFO");
        let targets: Vec<f64> = u.sensitivity.iter().map(|t| t.target_load_factor).collect();
        assert_eq!(targets, [0.80, 0.82, 0.85, 0.90]);
        assert_eq!(u.sensitivity[1].seat_shortfall_t12m, u.seat_shortfall_t12m);
        assert_eq!(u.sensitivity[1].months_above_target, u.months_above_target);
        assert_eq!(unmet_demand(test_ctx(), "SFO", 0.85).expect("SFO").sensitivity.len(), 3);
        assert!(u.caveats[0].contains("Actual rejected demand is unknown"));
        assert!(unmet_demand(test_ctx(), "ZZZ", 0.85).is_none());
    }
}
