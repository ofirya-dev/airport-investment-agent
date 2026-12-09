//! Capacity headroom deficit (worker 4): port of v2 analytics/unmet_demand.py.
use serde::Serialize;

use crate::model::Ctx;

#[derive(Debug, Clone, Serialize)]
pub struct UnmetDemand {
    pub airport: String,
    pub seat_shortfall_t12m: i64,
    pub months_above_target: i64,
    /// (target load factor, seat shortfall)
    pub target_sensitivity: Vec<(f64, i64)>,
}

pub fn unmet_demand(_ctx: &Ctx, _airport: &str, _target_load_factor: f64) -> Option<UnmetDemand> {
    todo!("worker 4")
}
pub fn render(_ctx: &Ctx, _u: &UnmetDemand) -> String {
    todo!("worker 4")
}
