//! Payback screen from filed revenue and the investor's capex (worker 4): port of v2 payback.py.
use serde::Serialize;

use crate::model::Ctx;

#[derive(Debug, Clone, Serialize)]
pub struct PaybackScreen {
    pub airport: String,
    pub payback_years: Option<f64>,
    pub payback_years_range: Option<(f64, f64)>,
    pub annual_operating_cash_usd: Option<f64>,
    pub needs: Vec<String>,
    /// Set when a sourced cap stops the computation (v2 `not_computed_because`).
    pub not_computed_because: Option<String>,
}

pub fn payback_screen(
    _ctx: &Ctx,
    _airport: &str,
    _capex_usd: Option<f64>,
    _added_annual_enplanements: Option<f64>,
    _target_payback_years: Option<f64>,
) -> Option<PaybackScreen> {
    todo!("worker 4")
}
pub fn render(_ctx: &Ctx, _p: &PaybackScreen) -> String {
    todo!("worker 4")
}
