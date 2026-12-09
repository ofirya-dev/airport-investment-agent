//! Feasibility screen (worker 2): port of v2 analytics/feasibility.py.
use serde::Serialize;

use crate::model::Ctx;

#[derive(Debug, Clone, Serialize)]
pub struct Feasibility {
    pub status: String, // investigate_terminal_expansion | potential_airfield_constraint | insufficient_evidence | weak_demand_signal
}

pub fn assess(_ctx: &Ctx, _airport: &str) -> Option<Feasibility> {
    todo!("worker 2")
}
