//! Regions and airport lookup (worker 2): port of v2 analytics/geography.py.
use crate::model::Ctx;

pub fn region_states(_region: &str) -> Option<Vec<&'static str>> {
    todo!("worker 2")
}
pub fn airports_in_states(_ctx: &Ctx, _states: &[&str]) -> Vec<String> {
    todo!("worker 2")
}
