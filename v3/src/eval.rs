//! `airport eval`: the agent against a fixed question set (`evals/cases.json`). No expected number
//! is typed in the file: each check names a tool call whose reply gives the truth at a JSON pointer,
//! so the set stays right when the snapshot is refreshed. `cargo test` checks the set offline; the
//! live run needs an API key and costs model calls.
use std::fmt::Write as _;

use anyhow::{Context, Result, bail};
use serde::Deserialize;
use serde_json::Value;

use crate::agent::{Agent, Session, Turn, USER_NUMBERS};
use crate::model::Ctx;
use crate::{grounding, tools};

const CASES: &str = include_str!("../evals/cases.json");

#[derive(Debug, Deserialize)]
pub struct Case {
    pub id: String,
    pub category: String,
    /// User messages of one session; the checks apply to the answer to the last one.
    pub turns: Vec<String>,
    /// Tools the last turn must call; `a|b` = either.
    pub tools: Vec<String>,
    /// `answer`, or `decline` (no tool may be called).
    pub expect: String,
    /// Words the answer must contain (case-insensitive); `a|b` = either.
    #[serde(default)]
    pub mentions: Vec<String>,
    pub checks: Vec<Check>,
}

/// A number the answer must state: `tool` called with `args`, read at `pointer`.
#[derive(Debug, Deserialize)]
pub struct Check {
    pub tool: String,
    pub args: Value,
    pub pointer: String,
}

pub fn cases() -> Result<Vec<Case>> {
    serde_json::from_str(CASES).context("evals/cases.json is not a valid case list")
}

/// The truth number of every check, from the tools themselves.
pub fn truths(ctx: &Ctx, case: &Case) -> Result<Vec<f64>> {
    let read = |c: &Check| {
        let reply: Value = serde_json::from_str(&tools::call(ctx, &c.tool, &c.args))?;
        let value = reply.pointer(&c.pointer).and_then(Value::as_f64);
        value.with_context(|| format!("{}: {} {} gives no number: {reply}", case.id, c.tool, c.pointer))
    };
    case.checks.iter().map(read).collect()
}

/// Why the answer fails the case (empty = pass). Warnings about numbers the user wrote are not failures.
pub fn score(case: &Case, turn: &Turn, truths: &[f64]) -> Vec<String> {
    let mut failures = Vec::new();
    let called = |spec: &str| spec.split('|').any(|tool| turn.tools_called.iter().any(|c| c == tool));
    failures.extend(case.tools.iter().filter(|t| !called(t)).map(|t| format!("did not call {t}")));
    if case.expect == "decline" && !turn.tools_called.is_empty() {
        failures.push(format!("called {} on a question it should decline", turn.tools_called.join(", ")));
    }
    for (check, truth) in case.checks.iter().zip(truths) {
        if !grounding::states(&turn.answer, *truth) {
            failures.push(format!("missing {} {} = {truth}", check.tool, check.pointer));
        }
    }
    let answer = turn.answer.to_lowercase();
    let says = |words: &str| words.split('|').any(|w| answer.contains(&w.to_lowercase()));
    failures.extend(case.mentions.iter().filter(|m| !says(m)).map(|m| format!("does not mention {m}")));
    failures.extend(turn.warnings.iter().filter(|w| !w.starts_with(USER_NUMBERS)).cloned());
    failures
}

/// The live run: every case in a fresh session; prints a table, optionally writes it as markdown
/// (`--out FILE`), and fails below a 100% pass rate.
pub fn run(args: &[String]) -> Result<()> {
    let out = match args {
        [] => None,
        [flag, file] if flag == "--out" => Some(file),
        _ => bail!("usage: airport eval [--out FILE]"),
    };
    let (ctx, agent, cases) = (Ctx::load(None)?, Agent::from_env()?, cases()?);
    let mut table = format!("Model: {}\n\n| case | category | result | failures |\n|---|---|---|---|\n", agent.model());
    let mut passed = 0;
    for case in &cases {
        let truths = truths(&ctx, case)?;
        let mut session = Session::default();
        let mut last = None;
        for question in &case.turns {
            last = Some(session.turn(&agent, &ctx, question));
        }
        let failures = match last.context("a case has no turns")? {
            Ok(turn) => score(case, &turn, &truths),
            Err(error) => vec![format!("turn failed: {error}")],
        };
        passed += usize::from(failures.is_empty());
        let result = if failures.is_empty() { "pass" } else { "FAIL" };
        writeln!(table, "| {} | {} | {result} | {} |", case.id, case.category, failures.join("; "))?;
    }
    writeln!(table, "\nPassed {passed} of {} ({:.0}%)", cases.len(), 100.0 * passed as f64 / cases.len() as f64)?;
    print!("{table}");
    if let Some(file) = out {
        std::fs::write(file, &table).with_context(|| format!("cannot write {file}"))?;
    }
    if passed < cases.len() {
        bail!("{} of {} cases failed", cases.len() - passed, cases.len());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn turn(answer: &str, tools: &[&str]) -> Turn {
        let tools_called = tools.iter().map(|t| t.to_string()).collect();
        Turn { answer: answer.into(), warnings: Vec::new(), tools_called }
    }

    #[test]
    fn every_case_resolves_against_the_snapshot() {
        let (ctx, cases) = (crate::data::test_ctx(), cases().unwrap());
        assert!((14..=16).contains(&cases.len()));
        let schemas = tools::schemas();
        let known = |name: &str| schemas.as_array().unwrap().iter().any(|t| t["name"] == name);
        for case in &cases {
            assert!(!case.turns.is_empty() && matches!(case.expect.as_str(), "answer" | "decline"), "{}", case.id);
            let named = case.tools.iter().flat_map(|t| t.split('|')).chain(case.checks.iter().map(|c| c.tool.as_str()));
            named.for_each(|name| assert!(known(name), "{}: unknown tool {name}", case.id));
            assert_eq!(truths(ctx, case).unwrap().len(), case.checks.len());
        }
    }

    #[test]
    fn the_scorer_needs_the_tools_the_numbers_and_no_warnings() {
        let (ctx, cases) = (crate::data::test_ctx(), cases().unwrap());
        let case = cases.iter().find(|c| c.id == "brief-sfo-unmet-demand").unwrap();
        let truths = truths(ctx, case).unwrap();
        let answer = format!("Deficit {} seats; load factor {:.1}%.", truths[0], truths[1] * 100.0);
        assert_eq!(score(case, &turn(&answer, &["unmet_demand"]), &truths), Vec::<String>::new());
        let failures = score(case, &turn("Deficit unknown.", &["unmet_demand"]), &truths);
        assert!(failures.len() == 2 && failures[0].contains("seat_shortfall_t12m"), "{failures:?}");
        assert_eq!(score(case, &turn(&answer, &[]), &truths), ["did not call unmet_demand"]);
        let mut warned = turn(&answer, &["unmet_demand"]);
        warned.warnings = vec![format!("{USER_NUMBERS}95%"), "unverified: 1,234".into()];
        assert_eq!(score(case, &warned, &truths), ["unverified: 1,234"]);
        let decline = cases.iter().find(|c| c.expect == "decline").unwrap();
        assert_eq!(score(decline, &turn("I cannot help with that.", &[]), &[]), Vec::<String>::new());
        assert_eq!(score(decline, &turn("No.", &["rank_airports"]), &[]).len(), 1);
    }
}
