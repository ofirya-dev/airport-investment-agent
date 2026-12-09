//! Expansion score, robustness and terminal-fit order (worker 2): port of v2 analytics/scoring.py.
use serde::Serialize;

use crate::model::Ctx;

#[derive(Debug, Clone, Serialize)]
pub struct AirportScore {
    pub airport: String,
    pub rank: usize,
    pub score: f64,
    /// (name, percentile 0..1 rounded to 4 dp, imputed)
    pub components: Vec<(String, f64, bool)>,
    pub feasibility_status: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Ranking {
    pub scores: Vec<AirportScore>,
    pub terminal_fit_order: Vec<String>,
    pub near_tie: Vec<String>,
}

pub fn rank_airports(_ctx: &Ctx, _airports: &[String]) -> Ranking {
    todo!("worker 2")
}
pub fn render(_ctx: &Ctx, _r: &Ranking) -> String {
    todo!("worker 2")
}
