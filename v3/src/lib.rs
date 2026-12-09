//! Airport terminal-investment agent, v3: deterministic analytics over a committed snapshot,
//! with an optional LLM chat loop whose every number must come from a tool result.

pub mod agent;
pub mod brief;
pub mod congestion;
pub mod data;
pub mod eval;
pub mod feasibility;
pub mod geography;
pub mod grounding;
pub mod kpis;
pub mod long_haul;
pub mod model;
pub mod payback;
pub mod reference;
#[cfg(feature = "refresh")]
pub mod refresh;
pub mod revenue;
pub mod scoring;
pub mod server;
pub mod tools;
pub mod unmet;
