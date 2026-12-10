//! Payback screen from filed revenue and the investor's capex.
//!
//! - annual operating cash = added enplanements x revenue per enplanement x margin
//! - simple payback (years) = capex / annual operating cash
//! - discounted payback at a 7% real rate r: n = -ln(1 - capex x r / cash) / ln(1 + r);
//!   none when cash never covers the return on capex (capex x r >= cash)
//!
//! Capex and added passengers come from the investor, never from the agent. Revenue per
//! enplanement and the margin before depreciation come from the airport's FAA Form 127 filing.
//! Undiscounted, before financing and taxes. A missing input is named in `needs`; a sourced
//! passenger or gate cap stops the computation. With a target payback period instead of a
//! traffic figure the formula runs backwards: the added enplanements a year the project needs.
use serde::Serialize;

use crate::model::{Ctx, commas, pct, round_to};
use crate::revenue;

pub const SENSITIVITY: f64 = 0.20;
/// Real discount rate for the discounted payback: an assumed cost of capital, not from the data.
pub const DISCOUNT_RATE: f64 = 0.07;
/// Below this filed margin the airport runs near break-even, so a payback on it would be
/// meaningless; the investor's own margin assumption is asked for instead.
pub const MIN_FILED_MARGIN: f64 = 0.05;
/// Limits on passengers or gates cap what a terminal can add.
const TERMINAL_CAP_KINDS: [&str; 2] = ["passenger_cap", "gate_cap"];
pub const ASSUMPTIONS: [&str; 6] = [
    "Capex and added enplanements are the investor's inputs, not estimates from the data.",
    "Revenue per enplanement and the margin are the airport's whole-airport historical averages \
     (FAA Form 127); extra passengers may earn a different amount.",
    "Simple payback: undiscounted, before financing, taxes and ramp-up; constant annual cash.",
    "Range: added enplanements and revenue per enplanement both 20% lower (slow end) or 20% \
     higher (fast end).",
    "Discounted payback: 7% real discount rate (an assumed cost of capital), end-of-year cash; 'never' when the yearly cash does not cover 7% of the capex.",
    "US terminals are usually funded through passenger facility charges, bonds repaid in airline \
     rates and federal grants, not from the operating margin alone; a payback on the margin is a \
     conservative screen, not the project's financing case.",
];

#[derive(Debug, Clone, Serialize)]
pub struct PaybackScreen {
    pub airport: String,
    pub name: String,
    pub capex_usd: Option<f64>,
    pub added_annual_enplanements: Option<f64>,
    pub revenue_per_enplanement: Option<f64>,
    pub revenue_source: String,
    /// Share of revenue left after operating costs before depreciation.
    pub operating_margin: Option<f64>,
    pub margin_source: String,
    pub annual_operating_cash_usd: Option<f64>,
    pub payback_years: Option<f64>,
    /// (fast end, slow end)
    pub payback_years_range: Option<(f64, f64)>,
    /// Real discount rate used for the discounted payback.
    pub discount_rate: f64,
    /// Discounted payback at `discount_rate`; None with a simple payback means it never pays back.
    pub discounted_payback_years: Option<f64>,
    /// Discounted payback at the fast and slow ends; None in a slot means never.
    pub discounted_payback_years_range: Option<(Option<f64>, Option<f64>)>,
    /// One line: the inputs and assumptions the figures rest on.
    pub assumptions_line: Option<String>,
    /// Inputs to ask the investor for; empty when the figure is computed. Costs are never invented.
    pub needs: Vec<String>,
    /// Set when a sourced cap stops the computation; holds the cap's sourced text.
    pub not_computed_because: Option<String>,
    pub target_payback_years: Option<f64>,
    /// capex / (target x revenue per enplanement x margin); a requirement, not a forecast.
    pub required_added_annual_enplanements: Option<i64>,
    /// Revenue per enplanement 20% higher / lower, as (low, high).
    pub required_range: Option<(i64, i64)>,
    pub required_share_of_t12m: Option<f64>,
    /// Reference points from the data to help choose a traffic input; not defaults.
    pub enplanements_t12m: i64,
    pub passenger_growth_t12m: Option<i64>,
    pub filed_enplanements: Option<i64>,
    pub assumptions: Vec<String>,
}

/// (revenue per enplanement, margin before depreciation) from the airport's latest Form 127 filing.
fn filed(ctx: &Ctx, airport: &str) -> (Option<f64>, Option<f64>) {
    let filing = revenue::filing(ctx, airport);
    let margin = filing.and_then(|f| {
        let rev = f.operating_revenue_usd.filter(|r| *r > 0)? as f64;
        Some((rev - f.operating_expenses_before_depreciation_usd? as f64) / rev)
    });
    (filing.and_then(|f| f.revenue_per_enplanement), margin)
}

/// Sourced passenger or gate caps at the airport, worded as the reason no payback is computed.
fn terminal_caps(ctx: &Ctx, airport: &str) -> Vec<String> {
    let caps = ctx.refs.constraints_for(airport).into_iter();
    caps.filter(|c| TERMINAL_CAP_KINDS.contains(&c.kind.as_str()))
        .map(|c| {
            format!(
                "{}: {} Whether the added passengers would be allowed under it is not checked, so \
                 no payback is computed on them.",
                c.kind.replace('_', " "),
                c.detail
            )
        })
        .collect()
}

/// Operating cash per added passenger: filed revenue per enplanement x filed margin before
/// depreciation. The error names why there is none: "no filing", "thin margin" (under
/// MIN_FILED_MARGIN) or "capped" (a sourced passenger or gate cap).
pub fn cash_per_enplanement(ctx: &Ctx, airport: &str) -> Result<f64, &'static str> {
    match filed(ctx, airport) {
        (Some(_), Some(m)) if m < MIN_FILED_MARGIN => Err("thin margin"),
        (Some(_), Some(_)) if !terminal_caps(ctx, airport).is_empty() => Err("capped"),
        (Some(rpe), Some(m)) => Ok(rpe * m),
        _ => Err("no filing"),
    }
}

pub fn payback_screen(
    ctx: &Ctx,
    airport: &str,
    capex_usd: Option<f64>,
    added_annual_enplanements: Option<f64>,
    target_payback_years: Option<f64>,
) -> Option<PaybackScreen> {
    let k = ctx.kpis.get(airport)?;
    // Only the latest fiscal year in the table is used; an airport without a filing for it has none.
    let year = revenue::latest_year(ctx);
    let filing = revenue::filing(ctx, &k.airport);
    let (rpe, filed_margin) = filed(ctx, &k.airport);
    let margin = filed_margin.filter(|m| *m >= MIN_FILED_MARGIN);
    let source = format!("FAA Form 127 FY{}", year.map_or("n/a".into(), |y| y.to_string()));

    let mut needs = Vec::new();
    if capex_usd.is_none() {
        needs.push("capex_usd: the project's capital cost".to_string());
    }
    if added_annual_enplanements.is_none() {
        needs.push("added_annual_enplanements: extra passengers a year the project would carry".into());
    }
    if rpe.is_none() {
        needs.push("revenue_per_enplanement: no Form 127 figure for this airport".into());
    }
    if margin.is_none() {
        needs.push(match filed_margin {
            Some(m) => format!(
                "operating_margin: the filed margin ({}) is too thin to fund capex from \
                 operations; give the margin the project would earn",
                pct(Some(m), 1)
            ),
            None => "operating_margin: no Form 127 figure for this airport".into(),
        });
    }
    if target_payback_years.is_some_and(|t| t <= 0.0) {
        needs.push("target_payback_years: must be greater than 0".into());
    }
    let target = target_payback_years.filter(|t| *t > 0.0);

    let caps = terminal_caps(ctx, &k.airport);
    let unit = cash_per_enplanement(ctx, &k.airport).ok();
    let payback = |capex: f64, cash: f64| (cash > 0.0).then(|| round_to(capex / cash, 1));

    let discounted = |capex: f64, cash: f64| {
        let x = 1.0 - capex * DISCOUNT_RATE / cash;
        (cash > 0.0 && x > 0.0).then(|| round_to(-x.ln() / (1.0 + DISCOUNT_RATE).ln(), 1))
    };
    let (mut cash, mut years, mut span) = (None, None, None);
    let (mut disc, mut disc_span, mut line) = (None, None, None);
    if let (Some(capex), Some(added), Some(unit)) = (capex_usd, added_annual_enplanements, unit) {
        let c = added * unit;
        years = payback(capex, c);
        span = years.map(|_| {
            (
                round_to(capex / (c * (1.0 + SENSITIVITY).powi(2)), 1),
                round_to(capex / (c * (1.0 - SENSITIVITY).powi(2)), 1),
            )
        });
        cash = Some(c.round_ties_even());
        if years.is_some() {
            disc = discounted(capex, c);
            disc_span = Some((
                discounted(capex, c * (1.0 + SENSITIVITY).powi(2)),
                discounted(capex, c * (1.0 - SENSITIVITY).powi(2)),
            ));
        }
        line = Some(format!(
            "capex ${} and {} added passengers a year (investor); ${:.2} revenue per passenger at a {} margin ({source}); {}% real discount rate; range = traffic and revenue both ±{}%",
            commas(capex.round() as i64),
            commas(added.round() as i64),
            rpe.unwrap_or_default(),
            pct(margin, 1),
            (DISCOUNT_RATE * 100.0).round(),
            SENSITIVITY * 100.0
        ));
    }

    let (mut required, mut required_range, mut share) = (None, None, None);
    if let (Some(capex), Some(target), Some(unit)) = (capex_usd, target, unit.filter(|u| *u > 0.0)) {
        let need = capex / (target * unit);
        let int = |x: f64| x.round_ties_even() as i64;
        required = Some(int(need));
        required_range = Some((int(need / (1.0 + SENSITIVITY)), int(need / (1.0 - SENSITIVITY))));
        share = (k.passengers_t12m != 0).then(|| round_to(need / k.passengers_t12m as f64, 3));
        if added_annual_enplanements.is_none() {
            needs.retain(|n| !n.starts_with("added_annual_enplanements")); // computed, not asked for
        }
    }

    Some(PaybackScreen {
        airport: k.airport.clone(),
        name: k.name.clone(),
        capex_usd,
        added_annual_enplanements,
        revenue_per_enplanement: rpe.map(|r| round_to(r, 2)),
        revenue_source: source.clone(),
        operating_margin: filed_margin.map(|m| round_to(m, 3)),
        margin_source: format!("{source}, operating revenue less operating expenses before depreciation"),
        annual_operating_cash_usd: cash,
        payback_years: years,
        payback_years_range: span,
        discount_rate: DISCOUNT_RATE,
        discounted_payback_years: disc,
        discounted_payback_years_range: disc_span,
        assumptions_line: line,
        needs,
        not_computed_because: (!caps.is_empty()).then(|| caps.join(" ")),
        target_payback_years,
        required_added_annual_enplanements: required,
        required_range,
        required_share_of_t12m: share,
        enplanements_t12m: k.passengers_t12m,
        passenger_growth_t12m: k.passengers_prior_t12m.map(|p| k.passengers_t12m - p),
        filed_enplanements: filing.and_then(|f| f.enplanements),
        assumptions: ASSUMPTIONS.iter().map(|a| a.to_string()).collect(),
    })
}

pub fn render(p: &PaybackScreen) -> String {
    let mut lines = vec![format!("Payback screen for {} {}", p.airport, p.name)];
    if let (Some(years), Some((fast, slow))) = (p.payback_years, p.payback_years_range) {
        let never = |y: Option<f64>| y.map_or("never".to_string(), |y| format!("{y:?}"));
        let (dfast, dslow) = p.discounted_payback_years_range.unwrap_or((None, None));
        let rate = (p.discount_rate * 100.0).round();
        lines.push(format!("  Simple payback: {years:?} years (low {slow:?} / base {years:?} / high {fast:?})"));
        lines.push(format!(
            "  Discounted payback at {rate}% real: {} (low {} / base {} / high {})",
            p.discounted_payback_years.map_or("never".to_string(), |y| format!("{y:?} years")),
            never(dslow),
            never(p.discounted_payback_years),
            never(dfast)
        ));
        lines.push("  (low = traffic and revenue 20% lower, high = 20% higher; 'never' = cash does not cover the return on capex)".into());
    }
    lines.extend(p.assumptions_line.iter().map(|x| format!("  Assumptions: {x}")));
    if let (Some(n), Some(range), Some(target)) =
        (p.required_added_annual_enplanements, p.required_range, p.target_payback_years)
    {
        lines.push(format!(
            "  Needs {} added passengers a year ({} of current traffic; range {range:?}) to pay \
             back in {target:?} years",
            commas(n),
            pct(p.required_share_of_t12m, 1)
        ));
    }
    lines.extend(p.not_computed_because.iter().map(|x| format!("  Not computed: {x}")));
    lines.extend(p.needs.iter().map(|x| format!("  Needs input: {x}")));
    lines.extend(p.assumptions.iter().map(|x| format!("Assumption: {x}")));
    lines.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::data::test_ctx;

    /// (revenue per enplanement, margin before depreciation) straight from the Form 127 filing.
    fn filed(code: &str) -> (f64, f64) {
        let f = revenue::filing(test_ctx(), code).expect("filing");
        let revenue = f.operating_revenue_usd.expect("revenue") as f64;
        let costs = f.operating_expenses_before_depreciation_usd.expect("costs") as f64;
        (f.revenue_per_enplanement.expect("revenue per enplanement"), (revenue - costs) / revenue)
    }
    fn screen(code: &str, capex: Option<f64>, added: Option<f64>, target: Option<f64>) -> PaybackScreen {
        payback_screen(test_ctx(), code, capex, added, target).expect(code)
    }

    #[test]
    fn payback_is_capex_over_annual_operating_cash() {
        let (capex, added) = (2e8, 3e5);
        let (rpe, margin) = filed("PWM");
        let cash = added * rpe * margin; // the formula in the module header, by hand
        let p = screen("PWM", Some(capex), Some(added), None);
        assert!(p.needs.is_empty() && p.not_computed_because.is_none());
        assert!((p.annual_operating_cash_usd.unwrap() - cash).abs() <= 0.5);
        let years = p.payback_years.unwrap();
        assert!((years - capex / cash).abs() <= 0.05, "{years} vs {}", capex / cash);
        // The range moves traffic and revenue 20% each way and brackets the central figure.
        let (fast, slow) = p.payback_years_range.unwrap();
        assert!(fast < years && years < slow);
        assert!((fast - capex / (cash * 1.2 * 1.2)).abs() <= 0.05 && (slow - capex / (cash * 0.8 * 0.8)).abs() <= 0.05);
        // Linear in capex, inverse in traffic.
        let double = |capex, added| screen("PWM", Some(capex), Some(added), None).payback_years.unwrap();
        assert!((double(2.0 * capex, added) - 2.0 * capex / cash).abs() <= 0.05);
        assert!((double(capex, 2.0 * added) - capex / (2.0 * cash)).abs() <= 0.05);
        // Discounted payback: present value of `n` years of cash at 7% equals capex.
        assert!(p.discounted_payback_years.is_none(), "PWM cash is under 7% of $200M: never at 7%");
        let small = screen("PWM", Some(capex / 10.0), Some(added), None);
        let (n, simple) = (small.discounted_payback_years.expect("pays back"), small.payback_years.unwrap());
        let pv = cash * (1.0 - 1.07f64.powf(-n)) / 0.07;
        assert!(n > simple && (pv - capex / 10.0).abs() / (capex / 10.0) < 0.01, "{n}: pv {pv}");
        assert!(p.assumptions_line.as_deref().is_some_and(|l| l.contains("7% real")));
        assert!(render(&p).contains("Discounted payback at 7% real: never"));
        // Cash below 7% of capex never pays back when discounted, though it has a simple payback.
        let never = screen("PWM", Some(capex), Some(capex * 0.05 / (rpe * margin)), None);
        assert!(never.payback_years.is_some() && never.discounted_payback_years.is_none());
    }

    #[test]
    fn target_payback_inverse_round_trips() {
        let (rpe, margin) = filed("PWM");
        for target in [10.0, 15.0, 25.0] {
            let p = screen("PWM", Some(2e8), None, Some(target));
            let need = p.required_added_annual_enplanements.unwrap();
            assert!((need as f64 - 2e8 / (target * rpe * margin)).abs() <= 0.5);
            let (low, high) = p.required_range.unwrap();
            assert!(low < need && need < high);
            assert!(p.needs.is_empty() && p.payback_years.is_none(), "a requirement, not a payback");
            let share = p.required_share_of_t12m.unwrap();
            assert!((share - need as f64 / p.enplanements_t12m as f64).abs() <= 0.0005);
            // The required traffic, fed back in, pays back in the target period.
            assert_eq!(screen("PWM", Some(2e8), Some(need as f64), None).payback_years, Some(target));
        }
    }

    #[test]
    fn missing_investor_inputs_are_asked_for_not_invented() {
        let p = screen("PWM", None, None, None);
        assert!(p.needs.iter().any(|n| n.starts_with("capex_usd")));
        assert!(p.needs.iter().any(|n| n.starts_with("added_annual_enplanements")));
        assert!(p.payback_years.is_none() && p.annual_operating_cash_usd.is_none() && p.required_range.is_none());
        assert!(payback_screen(test_ctx(), "ZZZ", Some(1e8), Some(1e5), None).is_none());
    }

    #[test]
    fn a_thin_filed_margin_stops_the_computation_with_a_reason() {
        let ctx = test_ctx();
        let mut thin = 0;
        for code in &ctx.kpis.universe {
            let p = screen(code, Some(1e8), Some(1e5), Some(20.0));
            let Some(margin) = p.operating_margin else { continue };
            if p.not_computed_because.is_some() {
                continue;
            }
            if margin < MIN_FILED_MARGIN - 0.0005 {
                thin += 1;
                assert!(p.needs.iter().any(|n| n.starts_with("operating_margin") && n.contains("too thin")), "{code}");
                assert!(p.payback_years.is_none() && p.required_added_annual_enplanements.is_none(), "{code}");
            } else if margin > MIN_FILED_MARGIN + 0.0005 && p.revenue_per_enplanement.is_some() {
                assert!(p.payback_years.is_some() && p.needs.is_empty(), "{code}");
            }
        }
        assert!(thin > 0, "the snapshot has airports filing a margin under 5%");
    }

    #[test]
    fn a_sourced_passenger_or_gate_cap_stops_the_computation_with_a_reason() {
        let ctx = test_ctx();
        let capped: Vec<&str> = ctx
            .refs
            .constraints
            .iter()
            .filter(|c| TERMINAL_CAP_KINDS.contains(&c.kind.as_str()))
            .map(|c| c.airport.as_str())
            .collect();
        assert!(capped.contains(&"SNA"));
        for code in &ctx.kpis.universe {
            let p = screen(code, Some(5e8), Some(5e5), Some(20.0));
            if capped.contains(&code.as_str()) {
                let reason = p.not_computed_because.expect(code);
                assert!(reason.contains("cap") && reason.contains("no payback is computed"), "{code}: {reason}");
                assert!(p.payback_years.is_none() && p.payback_years_range.is_none(), "{code}");
                assert!(p.annual_operating_cash_usd.is_none() && p.required_added_annual_enplanements.is_none());
            } else {
                assert!(p.not_computed_because.is_none(), "{code}: a flight limit is not a terminal cap");
            }
        }
    }
}
