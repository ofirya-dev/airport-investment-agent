//! Sourced reference tables: binding constraints and terminal gate counts, and the evidence
//! lines every answer prints from them.
use std::path::Path;

use anyhow::{Context, Result};

use crate::model::{BindingConstraint, GateCount, Reference, commas, round_to};

/// The one caveat every answer that shows gate counts carries.
pub const GATES_CAVEAT: &str = "Gate counts are supporting evidence only: throughput per gate, not utilisation; compare only \
     within the same gate basis; no count = not checked. They change no score, rank or status.";

/// T12M passengers per sourced gate (throughput, not utilisation).
pub fn passengers_per_gate(passengers_t12m: i64, gates: i64) -> f64 {
    round_to(passengers_t12m as f64 / gates as f64, 0)
}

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
                detail: f("detail")?,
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

    /// One line per sourced limit: kind, the fact, and where it is from.
    pub fn limit_lines(&self, airport: &str) -> Vec<String> {
        let line = |c: &&BindingConstraint| {
            format!("{}: {} (source: {}, checked {})", c.kind.replace('_', " "), c.detail, c.source_url, c.checked)
        };
        self.constraints_for(airport).iter().map(line).collect()
    }

    /// One evidence line for the sourced gate count, None when not checked.
    pub fn gate_line(&self, airport: &str, passengers_t12m: i64) -> Option<String> {
        let g = self.gates_for(airport)?;
        Some(format!(
            "{} gates ({} basis: {}) {}; {} T12M passengers per gate. Limitations: {} (source: {}, checked {})",
            g.gates,
            g.basis,
            g.definition,
            g.effective,
            commas(passengers_per_gate(passengers_t12m, g.gates) as i64),
            g.limitations,
            g.source_url,
            g.checked
        ))
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn loads_constraints_and_gates() {
        let refs = &crate::data::test_ctx().refs;
        let jfk = refs.constraints_for("jfk");
        assert!(jfk.len() >= 2 && jfk.iter().any(|c| c.kind == "slot_controlled"));
        assert!(refs.constraints_for("ZZZ").is_empty());
        let bos = refs.gates_for("bos").unwrap();
        assert_eq!((bos.gates, bos.basis.as_str()), (105, "contact"));
        assert_eq!(refs.gates_for("PWM").unwrap().gates, 14);
        assert!(refs.gates_for("ZZZ").is_none());
    }
}
