//! Payback screen from filed revenue and the investor's capex (worker 4): port of v2 payback.py.
//!
//! - annual operating cash = added enplanements x revenue per enplanement x margin
//! - simple payback (years) = capex / annual operating cash
//!
//! Capex and added passengers come from the investor, never from the agent. Revenue per
//! enplanement and the margin before depreciation come from the airport's FAA Form 127 filing.
//! Undiscounted, before financing and taxes. A missing input is named in `needs`; a sourced
//! passenger or gate cap stops the computation. With a target payback period instead of a
//! traffic figure the formula runs backwards: the added enplanements a year the project needs.
use serde::Serialize;

use crate::brief::{commas, pct, round_to};
use crate::model::Ctx;
use crate::revenue;

pub const SENSITIVITY: f64 = 0.20;
/// Below this filed margin the airport runs near break-even, so a payback on it would be
/// meaningless; the investor's own margin assumption is asked for instead.
pub const MIN_FILED_MARGIN: f64 = 0.05;
/// Limits on passengers or gates cap what a terminal can add.
const TERMINAL_CAP_KINDS: [&str; 2] = ["passenger_cap", "gate_cap"];
pub const ASSUMPTIONS: [&str; 5] = [
    "Capex and added enplanements are the investor's inputs, not estimates from the data.",
    "Revenue per enplanement and the margin are the airport's whole-airport historical averages \
     (FAA Form 127) unless overridden; extra passengers may earn a different amount.",
    "Simple payback: undiscounted, before financing, taxes and ramp-up; constant annual cash.",
    "Range: added enplanements and revenue per enplanement both 20% lower (slow end) or 20% \
     higher (fast end).",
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
    /// Inputs to ask the investor for; empty when the figure is computed. Costs are never invented.
    pub needs: Vec<String>,
    /// Set when a sourced cap stops the computation (v2 `not_computed_because`).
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
    /// Payback if the project carried last year's passenger growth again each year (capex given,
    /// no traffic input). A scenario from the data, not a forecast.
    pub growth_scenario_payback_years: Option<f64>,
    pub assumptions: Vec<String>,
}

pub fn payback_screen(
    ctx: &Ctx,
    airport: &str,
    capex_usd: Option<f64>,
    added_annual_enplanements: Option<f64>,
    target_payback_years: Option<f64>,
) -> Option<PaybackScreen> {
    let k = ctx.kpis.get(airport)?;
    // v2 reads the latest fiscal year in the table; an airport without a filing for it has none.
    let year = ctx.snap.cats.iter().map(|f| f.fiscal_year).max();
    let filing = revenue::filing(ctx, &k.airport).filter(|f| Some(f.fiscal_year) == year);
    let rpe = filing.and_then(|f| f.revenue_per_enplanement);
    let filed_margin = filing.and_then(|f| {
        let rev = f.operating_revenue_usd.filter(|r| *r > 0)? as f64;
        Some((rev - f.operating_expenses_before_depreciation_usd? as f64) / rev)
    });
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

    let caps: Vec<String> = ctx
        .refs
        .constraints_for(&k.airport)
        .into_iter()
        .filter(|c| TERMINAL_CAP_KINDS.contains(&c.kind.as_str()))
        .map(|c| {
            format!(
                "{}: {} Whether the added passengers would be allowed under it is not checked, so \
                 no payback is computed on them.",
                c.kind.replace('_', " "),
                c.detail
            )
        })
        .collect();
    // Revenue per enplanement x margin, only where a payback may be computed at all.
    let unit = rpe.zip(margin).map(|(r, m)| r * m).filter(|_| caps.is_empty());
    let payback = |capex: f64, cash: f64| (cash > 0.0).then(|| round_to(capex / cash, 1));

    let (mut cash, mut years, mut span) = (None, None, None);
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

    let growth = k.passengers_prior_t12m.map(|p| k.passengers_t12m - p);
    let scenario = match (capex_usd, added_annual_enplanements, growth.filter(|g| *g > 0), unit) {
        (Some(capex), None, Some(g), Some(unit)) => payback(capex, g as f64 * unit),
        _ => None,
    };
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
        needs,
        not_computed_because: (!caps.is_empty()).then(|| caps.join(" ")),
        target_payback_years,
        required_added_annual_enplanements: required,
        required_range,
        required_share_of_t12m: share,
        enplanements_t12m: k.passengers_t12m,
        passenger_growth_t12m: growth,
        filed_enplanements: filing.and_then(|f| f.enplanements),
        growth_scenario_payback_years: scenario,
        assumptions: ASSUMPTIONS.iter().map(|a| a.to_string()).collect(),
    })
}

pub fn render(_ctx: &Ctx, p: &PaybackScreen) -> String {
    let mut lines = vec![format!("Payback screen for {} {}", p.airport, p.name)];
    if let (Some(years), Some(range)) = (p.payback_years, p.payback_years_range) {
        lines.push(format!("  Payback {years:?} years (range {range:?})"));
    }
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
