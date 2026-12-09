//! Snapshot loading (worker 1): Parquet files listed in manifest.json, sha256-checked.
use std::path::Path;

use crate::model::Snapshot;

impl Snapshot {
    pub fn load(_dir: &Path) -> anyhow::Result<Snapshot> {
        todo!("worker 1")
    }
}
