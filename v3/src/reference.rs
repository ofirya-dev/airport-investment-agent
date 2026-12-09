//! Sourced reference tables: binding constraints and terminal gate counts.
use std::path::Path;

use anyhow::{Context, Result};

use crate::model::{BindingConstraint, GateCount, Reference};

/// Rows of a headed CSV as closures from column name to trimmed cell.
fn rows<T>(path: &Path, make: impl Fn(&dyn Fn(&str) -> Result<String>) -> Result<T>) -> Result<Vec<T>> {
    let mut reader = csv::Reader::from_path(path).with_context(|| format!("reading {}", path.display()))?;
    let headers = reader.headers()?.clone();
    let mut out = Vec::new();
    for record in reader.records() {
        let record = record?;
        out.push(make(&|name| {
            let at = headers.iter().position(|h| h == name);
            let at = at.with_context(|| format!("{}: no column {name}", path.display()))?;
            Ok(record.get(at).unwrap_or("").trim().to_string())
        })?);
    }
    Ok(out)
}

impl Reference {
    pub fn load(dir: &Path) -> Result<Reference> {
        let constraints = rows(&dir.join("binding_constraints.csv"), |f| {
            Ok(BindingConstraint {
                airport: f("airport")?.to_uppercase(),
                kind: f("kind")?,
                limits: f("limits")?,
                detail: f("detail")?,
                effective: f("effective")?,
                source_title: f("source_title")?,
                source_url: f("source_url")?,
                checked: f("checked")?,
            })
        })?;
        let gates = rows(&dir.join("terminal_gates.csv"), |f| {
            Ok(GateCount {
                airport: f("airport")?.to_uppercase(),
                gates: f("gates")?.parse().context("terminal_gates.csv: gates is not a whole number")?,
                basis: f("basis")?,
                definition: f("definition")?,
                effective: f("effective")?,
                source_title: f("source_title")?,
                source_url: f("source_url")?,
                checked: f("checked")?,
                limitations: f("limitations")?,
            })
        })?;
        Ok(Reference { constraints, gates })
    }

    pub fn constraints_for(&self, airport: &str) -> Vec<&BindingConstraint> {
        let code = airport.trim().to_uppercase();
        self.constraints.iter().filter(|c| c.airport == code).collect()
    }

    pub fn gates_for(&self, airport: &str) -> Option<&GateCount> {
        let code = airport.trim().to_uppercase();
        self.gates.iter().find(|g| g.airport == code)
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn loads_constraints_and_gates() {
        let refs = &crate::data::test_ctx().refs;
        let jfk = refs.constraints_for("jfk");
        assert!(jfk.len() >= 2 && jfk.iter().any(|c| c.kind == "slot_controlled" && c.limits == "flights"));
        assert!(refs.constraints_for("ZZZ").is_empty());
        let bos = refs.gates_for("bos").unwrap();
        assert_eq!((bos.gates, bos.basis.as_str()), (105, "contact"));
        assert_eq!(refs.gates_for("PWM").unwrap().gates, 14);
        assert!(refs.gates_for("ZZZ").is_none());
    }
}
