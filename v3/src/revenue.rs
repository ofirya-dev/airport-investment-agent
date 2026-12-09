//! Form 127 revenue per enplanement (worker 1): port of v2 analytics/revenue.py.
use serde::Serialize;

use crate::model::Ctx;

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

/// Latest filing per airport (IATA code; maps to FAA LOC ID like v2 `faa_loc_id`).
pub fn filing<'a>(_ctx: &'a Ctx, _airport: &str) -> Option<&'a crate::model::CatsFiling> {
    todo!("worker 1")
}

pub fn compare_revenue(_ctx: &Ctx, _airports: &[String]) -> Vec<AirportRevenue> {
    todo!("worker 1")
}
