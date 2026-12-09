//! `airport eval`: the agent against a fixed question set (`evals/cases.json`). No expected number
//! is typed in the file: each check names a tool call whose reply gives the truth at a JSON pointer,
//! so the set stays right when the snapshot is refreshed. `cargo test` and `eval --offline` check the
//! set without a model; the live run needs an API key and costs model calls.
use std::collections::BTreeMap;
use std::fmt::Write as _;
use std::time::Instant;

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
    // A question with no data behind it (decline, missing data) must not get a figure.
    if case.checks.is_empty() && (case.expect == "decline" || case.category == "missing-data") {
        let user = grounding::evidence_numbers(&case.turns.iter().cloned().map(Value::String).collect::<Vec<_>>());
        if !grounding::check_grounding(&turn.answer, &[], &user).unsupported.is_empty() {
            failures.push("states a figure on a question with no data".into());
        }
    }
    let answer = turn.answer.to_lowercase();
    let says = |words: &str| words.split('|').any(|w| answer.contains(&w.to_lowercase()));
    failures.extend(case.mentions.iter().filter(|m| !says(m)).map(|m| format!("does not mention {m}")));
    failures.extend(turn.warnings.iter().filter(|w| !w.starts_with(USER_NUMBERS)).cloned());
    failures
}

const USAGE: &str = "usage: airport eval [--offline] [--out FILE]";

/// `--offline`: every truth from the tools and whether the tool's own text states it (no model, no key).
/// Otherwise the live run, every case in a fresh session. Prints a markdown table, optionally writes
/// it (`--out FILE`), and fails on a missing or unstated truth, or below a 100% pass rate.
pub fn run(args: &[String]) -> Result<()> {
    let (mut offline, mut out, mut rest) = (false, None, args.iter());
    while let Some(arg) = rest.next() {
        match arg.as_str() {
            "--offline" => offline = true,
            "--out" => out = Some(rest.next().context(USAGE)?),
            _ => bail!(USAGE),
        }
    }
    let (ctx, cases) = (Ctx::load(None)?, cases()?);
    let (table, failed) = if offline { truth_table(&ctx, &cases)? } else { live(&ctx, &cases)? };
    print!("{table}");
    if let Some(file) = out {
        std::fs::write(file, &table).with_context(|| format!("cannot write {file}"))?;
    }
    if failed > 0 {
        bail!("{failed} {} failed", if offline { "checks" } else { "cases" });
    }
    Ok(())
}

/// One row per check: the truth, and whether the tool's rendered `text` (shown to the model) states it.
/// `airport_kpis` replies carry no text, so their rows say so instead.
fn truth_table(ctx: &Ctx, cases: &[Case]) -> Result<(String, usize)> {
    let mut table = String::from("| case | category | tool | pointer | truth | stated in tool text |\n");
    table.push_str("|---|---|---|---|---|---|\n");
    let (mut tally, mut unstated) = (BTreeMap::<&str, (usize, usize)>::new(), 0);
    for case in cases {
        let counts = tally.entry(&case.category).or_default();
        counts.0 += 1;
        for (check, truth) in case.checks.iter().zip(truths(ctx, case)?) {
            counts.1 += 1;
            let reply: Value = serde_json::from_str(&tools::call(ctx, &check.tool, &check.args))?;
            let stated = reply["text"]
                .as_str()
                .map_or("no text field", |text| if grounding::states(text, truth) { "yes" } else { "no" });
            unstated += usize::from(stated == "no");
            writeln!(
                table,
                "| {} | {} | {} | {} | {truth} | {stated} |",
                case.id, case.category, check.tool, check.pointer
            )?;
        }
    }
    writeln!(table)?;
    tally.iter().try_for_each(|(category, (n, m))| writeln!(table, "{category}: {n} cases, {m} checks"))?;
    let checks: usize = tally.values().map(|c| c.1).sum();
    writeln!(table, "total: {} cases, {checks} checks, {unstated} not stated in the tool text", cases.len())?;
    Ok((table, unstated))
}

fn live(ctx: &Ctx, cases: &[Case]) -> Result<(String, usize)> {
    let agent = Agent::from_env()?;
    let mut table =
        format!("Model: {}\n\n| case | category | result | tools called | seconds | failures |\n", agent.model());
    table.push_str("|---|---|---|---|---|---|\n");
    let (mut tally, mut answers) = (BTreeMap::<&str, (usize, usize)>::new(), String::from("\n## Answers\n"));
    for case in cases {
        let (truths, started, mut session) = (truths(ctx, case)?, Instant::now(), Session::default());
        let mut last = None;
        for question in &case.turns {
            last = Some(session.turn(&agent, ctx, question));
        }
        let (failures, called) = match last.context("a case has no turns")? {
            Ok(turn) => {
                if matches!(case.category.as_str(), "assignment" | "follow-up") {
                    let question = case.turns.last().map_or("", String::as_str);
                    writeln!(answers, "\n### {}\n\n> {question}\n\n{}", case.id, turn.answer.trim())?;
                }
                (score(case, &turn, &truths), turn.tools_called.len())
            }
            Err(error) => (vec![format!("turn failed: {error}")], 0),
        };
        let counts = tally.entry(&case.category).or_default();
        *counts = (counts.0 + usize::from(failures.is_empty()), counts.1 + 1);
        let (result, seconds) = (if failures.is_empty() { "pass" } else { "FAIL" }, started.elapsed().as_secs_f64());
        let (id, category, failures) = (&case.id, &case.category, failures.join("; "));
        writeln!(table, "| {id} | {category} | {result} | {called} | {seconds:.1} | {failures} |")?;
    }
    writeln!(table)?;
    tally.iter().try_for_each(|(category, (passed, n))| writeln!(table, "{category}: {passed}/{n}"))?;
    let passed: usize = tally.values().map(|c| c.0).sum();
    writeln!(table, "Passed {passed} of {} ({:.0}%)", cases.len(), 100.0 * passed as f64 / cases.len() as f64)?;
    table.push_str(&answers);
    Ok((table, cases.len() - passed))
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
        assert_eq!(cases.len(), 16);
        // The brief's four questions, one case each, each on its own tool.
        let brief: Vec<&str> = cases
            .iter()
            .filter(|c| c.category == "assignment")
            .flat_map(|c| c.tools.iter().map(String::as_str))
            .collect();
        assert_eq!(brief, ["rank_airports", "compare_congestion", "long_haul_share", "unmet_demand"]);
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
        // No data behind the question: an invented figure fails, a number from the question does not.
        let missing = cases.iter().find(|c| c.id == "unknown-airport").unwrap();
        let tools = ["resolve_airport"];
        let invented = score(missing, &turn("Atlantis has a load factor of 83.4%.", &tools), &[]);
        assert_eq!(invented, ["states a figure on a question with no data"]);
        assert_eq!(score(decline, &turn("I cannot pick a stock for you.", &[]), &[]), Vec::<String>::new());
        assert!(score(missing, &turn("No airport matches Atlantis.", &tools), &[]).is_empty());
    }

    #[test]
    fn committed_truth_table_matches_the_snapshot() {
        let (table, unstated) = truth_table(crate::data::test_ctx(), &cases().unwrap()).unwrap();
        assert_eq!(unstated, 0);
        assert_eq!(table.replace("\r\n", "\n"), include_str!("../evals/truths.md").replace("\r\n", "\n"));
    }
}
