//! Runtime number-grounding check (worker 3): port of v2 agent/grounding.py.

/// Numbers in `answer` that do not appear in any tool output (empty = grounded).
pub fn ungrounded(_answer: &str, _tool_outputs: &[String], _question: &str) -> Vec<String> {
    todo!("worker 3")
}
