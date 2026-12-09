//! KPI table (worker 1): port of v2 analytics/kpis.py.
use crate::model::{KpiTable, Kpis, Snapshot};

pub const UNIVERSE_MIN_PASSENGERS: i64 = 100_000;

impl KpiTable {
    pub fn build(_snap: &Snapshot) -> KpiTable {
        todo!("worker 1")
    }
    pub fn get(&self, _airport: &str) -> Option<&Kpis> {
        todo!("worker 1")
    }
    /// Share of the universe below `value` (ties count half), 0..1; `metric` is a Kpis field name.
    pub fn percentile(&self, _metric: &str, _value: Option<f64>) -> Option<f64> {
        todo!("worker 1")
    }
    /// Numeric KPI by field name (e.g. "load_factor"), None when missing.
    pub fn metric(_k: &Kpis, _metric: &str) -> Option<f64> {
        todo!("worker 1")
    }
    pub fn t12m_label(&self) -> String {
        todo!("worker 1")
    }
    pub fn ontime_label(&self) -> String {
        todo!("worker 1")
    }
}
