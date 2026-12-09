//! Typed tools the model can call (worker 3): JSON schemas + dispatch onto the analytics.
use serde_json::Value;

use crate::model::Ctx;

/// OpenAI Responses API `tools` array.
pub fn schemas() -> Value {
    todo!("worker 3")
}
/// Run one tool call; returns the JSON text given back to the model.
pub fn call(_ctx: &Ctx, _name: &str, _args: &Value) -> String {
    todo!("worker 3")
}
