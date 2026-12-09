//! Long-haul share by route (worker 4): port of v2 analytics/long_haul.py.
use serde::Serialize;

use crate::model::Ctx;

#[derive(Debug, Clone, Serialize)]
pub struct LongHaulShare {
    pub airport: String,
    pub threshold_mi: i64,
}

pub fn long_haul_share(_ctx: &Ctx, _airport: &str, _threshold_mi: i64) -> Option<LongHaulShare> {
    todo!("worker 4")
}
pub fn render(_ctx: &Ctx, _l: &LongHaulShare) -> String {
    todo!("worker 4")
}
