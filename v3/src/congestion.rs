//! Congestion index (worker 2): port of v2 analytics/congestion.py.
use serde::Serialize;

use crate::model::Ctx;

#[derive(Debug, Clone, Serialize)]
pub struct AirportCongestion {
    pub airport: String,
    pub index: Option<f64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct CongestionComparison {
    pub airports: Vec<AirportCongestion>,
}

pub fn compare_congestion(_ctx: &Ctx, _airports: &[String]) -> CongestionComparison {
    todo!("worker 2")
}
pub fn render(_ctx: &Ctx, _c: &CongestionComparison) -> String {
    todo!("worker 2")
}
