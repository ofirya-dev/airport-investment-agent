//! Sourced reference tables (worker 1): binding constraints and terminal gate counts.
use std::path::Path;

use crate::model::{BindingConstraint, GateCount, Reference};

impl Reference {
    pub fn load(_dir: &Path) -> anyhow::Result<Reference> {
        todo!("worker 1")
    }
    pub fn constraints_for(&self, _airport: &str) -> Vec<&BindingConstraint> {
        todo!("worker 1")
    }
    pub fn gates_for(&self, _airport: &str) -> Option<&GateCount> {
        todo!("worker 1")
    }
}
