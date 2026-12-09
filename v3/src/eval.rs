//! `airport eval`: the agent against a fixed question set (`evals/cases.json`). No expected number
//! is typed in the file: each check names a tool call whose reply gives the truth at a JSON pointer,
//! so the set stays right when the snapshot is refreshed. `cargo test` and `eval --offline` check the
//! set without a model (truths, plus a scripted replay through the agent loop and the scorer); the
//! live run needs an API key and costs model calls.
use std::collections::BTreeMap;
use std::fmt::Write as _;
use std::time::Instant;

use anyhow::{Context, Result, bail};
use serde::Deserialize;
use serde_json::{Value, json};

use crate::agent::{Agent, Session, Turn, USER_NUMBERS};
use crate::model::{Ctx, round_to};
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
    /// Reasoning rubric: one keyword group (`a|b` = either) per criterion the explanation should
    /// cover (the "why", the stated assumption, the caveat). Scored apart from pass/fail.
    #[serde(default)]
    pub reasoning: Vec<String>,
}

/// Rubric criteria the answer meets, of the case's total (a keyword check, not an LLM judge).
pub fn rubric(case: &Case, answer: &str) -> (usize, usize) {
    let answer = answer.to_lowercase();
    let met = case.reasoning.iter().filter(|g| g.split('|').any(|w| answer.contains(&w.to_lowercase()))).count();
    (met, case.reasoning.len())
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

/// Tool replies by `tool args`, so a call shared by checks, the table and the replay runs once.
type Replies = BTreeMap<String, Value>;

/// One check's tool reply and the number at its pointer.
fn read(ctx: &Ctx, replies: &mut Replies, case_id: &str, check: &Check) -> Result<(Value, f64)> {
    let key = format!("{} {}", check.tool, check.args);
    let reply = match replies.get(&key) {
        Some(reply) => reply.clone(),
        None => {
            let reply: Value = serde_json::from_str(&tools::call(ctx, &check.tool, &check.args))?;
            replies.entry(key).or_insert(reply).clone()
        }
    };
    let value = reply.pointer(&check.pointer).and_then(Value::as_f64);
    let value = value.with_context(|| format!("{case_id}: {} {} gives no number: {reply}", check.tool, check.pointer));
    Ok((reply, value?))
}

/// The truth number of every check, from the tools themselves.
pub fn truths(ctx: &Ctx, case: &Case) -> Result<Vec<f64>> {
    let mut replies = Replies::new();
    case.checks.iter().map(|c| read(ctx, &mut replies, &case.id, c).map(|r| r.1)).collect()
}

/// Harness self-check, not model quality: a scripted stand-in for the model calls each check's tool
/// (a required tool no check covers gets the question as its query: only `resolve_airport` needs
/// that), then answers with the tool texts and the case's `mentions`; declines call nothing. Earlier
/// turns are answered "Noted.". The failures `score` finds in the last answer (empty = pass).
fn replay(ctx: &Ctx, replies: &mut Replies, case: &Case) -> Result<Vec<String>> {
    let say = |text: &str| json!({"id": "r", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]});
    let (last, earlier) = case.turns.split_last().context("a case has no turns")?;
    let mut session = Session::default();
    for question in earlier {
        session.turn_with(ctx, question, &mut |_, _| Ok(say("Noted.")))?;
    }
    let (mut calls, mut lines, mut truths) = (Vec::new(), Vec::new(), Vec::new());
    for check in &case.checks {
        let (reply, truth) = read(ctx, replies, &case.id, check)?;
        let fallback = || format!("{}: {}", check.pointer, round_to(truth, 4)); // airport_kpis has no text
        let text = reply["text"].as_str().map_or_else(fallback, Into::into);
        // Source URLs are left out: grounding reads digits inside a URL as figures (e.g. `...-5856%20v.28.pdf`).
        let text = text.split(' ').filter(|w| !w.contains("://")).collect::<Vec<_>>().join(" ");
        lines.extend((!lines.contains(&text)).then_some(text));
        let call = (check.tool.as_str(), &check.args);
        calls.extend((!calls.contains(&call)).then_some(call));
        truths.push(truth);
    }
    let query = json!({"query": last});
    for spec in &case.tools {
        if !spec.split('|').any(|tool| calls.iter().any(|c| c.0 == tool)) {
            calls.push((spec.split('|').next().unwrap_or_default(), &query));
        }
    }
    let words = case.mentions.iter().chain(&case.reasoning);
    lines.extend(words.map(|m| m.split('|').next().unwrap_or_default().to_string()));
    if case.expect == "decline" {
        lines = vec!["I can only help with US airport investment questions.".into()];
    }
    let items = calls.iter().enumerate().map(|(i, (name, args))| {
        json!({"type": "function_call", "call_id": format!("c{i}"), "name": name, "arguments": args.to_string()})
    });
    // The first request gets the calls (if any), every later one the answer.
    let mut first = (!calls.is_empty()).then(|| json!({"id": "r", "output": items.collect::<Vec<_>>()}));
    let turn = session.turn_with(ctx, last, &mut |_, _| Ok(first.take().unwrap_or_else(|| say(&lines.join("\n")))))?;
    let mut failures = score(case, &turn, &truths);
    let (met, n) = rubric(case, &turn.answer);
    failures.extend((met < n).then(|| format!("reasoning rubric {met}/{n}")));
    Ok(failures)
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

const USAGE: &str = "usage: airport eval [--offline] [--runs N] [--out FILE]";

/// `--offline`: every truth from the tools, whether the tool's own text states it, and the scripted
/// replay (no model, no key). Otherwise the live run, every case in a fresh session. Prints a markdown
/// table, optionally writes it (`--out FILE`), and fails on a missing or unstated truth, a failed
/// replay, or below a 100% pass rate.
pub fn run(args: &[String]) -> Result<()> {
    let (mut offline, mut out, mut runs, mut rest) = (false, None, 1, args.iter());
    while let Some(arg) = rest.next() {
        match arg.as_str() {
            "--offline" => offline = true,
            "--out" => out = Some(rest.next().context(USAGE)?),
            "--runs" => runs = rest.next().and_then(|n| n.parse().ok()).filter(|n| *n > 0).context(USAGE)?,
            _ => bail!(USAGE),
        }
    }
    let (ctx, cases) = (Ctx::load(None)?, cases()?);
    let (table, failed) = if offline { truth_table(&ctx, &cases)? } else { live(&ctx, &cases, runs)? };
    print!("{table}");
    if let Some(file) = out {
        std::fs::write(file, &table).with_context(|| format!("cannot write {file}"))?;
    }
    if failed > 0 {
        bail!("{failed} {} failed", if offline { "checks or replays" } else { "cases" });
    }
    Ok(())
}

/// One row per check: the truth, and whether the tool's rendered `text` (shown to the model) states it.
/// `airport_kpis` replies carry no text, so their rows say so instead.
fn truth_table(ctx: &Ctx, cases: &[Case]) -> Result<(String, usize)> {
    let mut table = String::from("| case | category | tool | pointer | truth | stated in tool text |\n");
    table.push_str("|---|---|---|---|---|---|\n");
    let (mut tally, mut unstated, mut replies) = (BTreeMap::<&str, (usize, usize)>::new(), 0, Replies::new());
    for case in cases {
        let counts = tally.entry(&case.category).or_default();
        counts.0 += 1;
        for check in &case.checks {
            counts.1 += 1;
            let (reply, truth) = read(ctx, &mut replies, &case.id, check)?;
            let stated = reply["text"]
                .as_str()
                .map_or("no text field", |text| if grounding::states(text, truth) { "yes" } else { "no" });
            unstated += usize::from(stated == "no");
            writeln!(
                table,
                "| {} | {} | {} | {} | {} | {stated} |",
                case.id,
                case.category,
                check.tool,
                check.pointer,
                round_to(truth, 4)
            )?;
        }
    }
    writeln!(table)?;
    tally.iter().try_for_each(|(category, (n, m))| writeln!(table, "{category}: {n} cases, {m} checks"))?;
    let checks: usize = tally.values().map(|c| c.1).sum();
    writeln!(table, "total: {} cases, {checks} checks, {unstated} not stated in the tool text", cases.len())?;
    let failed: Vec<String> = cases
        .iter()
        .filter_map(|c| match replay(ctx, &mut replies, c) {
            Ok(failures) if failures.is_empty() => None,
            result => Some(format!("{}: {}", c.id, result.map_or_else(|e| e.to_string(), |f| f.join("; ")))),
        })
        .collect();
    let (passed, n) = (cases.len() - failed.len(), cases.len());
    writeln!(table, "Scripted replay (harness self-check, not model quality): {passed}/{n} pass")?;
    failed.iter().try_for_each(|f| writeln!(table, "- replay FAIL {f}"))?;
    Ok((table, unstated + failed.len()))
}

/// The live run, `runs` times (each case in a fresh session every time). The table shows the last
/// run plus any FAIL of an earlier run; the summary gives the pass rate of each run, its spread,
/// the reasoning rubric and latency.
fn live(ctx: &Ctx, cases: &[Case], runs: usize) -> Result<(String, usize)> {
    let agent = Agent::from_env()
        .context("the live eval needs OPENAI_API_KEY; `airport eval --offline` checks the set without one")?;
    let mut table = format!(
        "Model: {}, runs: {runs}\n\n| case | category | result | tools called | seconds | rubric | failures |\n",
        agent.model()
    );
    table.push_str("|---|---|---|---|---|---|---|\n");
    let (mut rates, mut seconds_all, mut rubric_all) = (Vec::new(), Vec::new(), (0, 0));
    let (mut answers, mut failed) = (String::from("\n## Answers (last run)\n"), 0);
    let mut tally = BTreeMap::<&str, (usize, usize)>::new();
    for run in 1..=runs {
        let last_run = run == runs;
        let mut passed = 0;
        for case in cases {
            let (truths, started, mut session) = (truths(ctx, case)?, Instant::now(), Session::default());
            let mut last = None;
            for question in &case.turns {
                last = Some(session.turn(&agent, ctx, question));
            }
            let (failures, called, (met, n)) = match last.context("a case has no turns")? {
                Ok(turn) => {
                    if last_run && matches!(case.category.as_str(), "assignment" | "follow-up") {
                        let question = case.turns.last().map_or("", String::as_str);
                        writeln!(answers, "\n### {}\n\n> {question}\n\n{}", case.id, turn.answer.trim())?;
                    }
                    (score(case, &turn, &truths), turn.tools_called.len(), rubric(case, &turn.answer))
                }
                Err(error) => (vec![format!("turn failed: {error}")], 0, (0, case.reasoning.len())),
            };
            let seconds = started.elapsed().as_secs_f64();
            seconds_all.push(seconds);
            rubric_all = (rubric_all.0 + met, rubric_all.1 + n);
            passed += usize::from(failures.is_empty());
            let counts = tally.entry(&case.category).or_default();
            *counts = (counts.0 + usize::from(failures.is_empty()), counts.1 + 1);
            // Every run counts toward the exit status; FAIL rows of any run, pass rows of the last.
            failed += usize::from(!failures.is_empty());
            if last_run || !failures.is_empty() {
                let result = if failures.is_empty() { "pass" } else { "FAIL" };
                let failures =
                    if failures.is_empty() { String::new() } else { format!("run {run}: {}", failures.join("; ")) };
                let (id, category) = (&case.id, &case.category);
                let rubric = if n == 0 { "-".to_string() } else { format!("{met}/{n}") };
                writeln!(table, "| {id} | {category} | {result} | {called} | {seconds:.1} | {rubric} | {failures} |")?;
            }
        }
        rates.push(100.0 * passed as f64 / cases.len() as f64);
    }
    writeln!(table)?;
    tally.iter().try_for_each(|(category, (passed, n))| writeln!(table, "{category}: {passed}/{n} (all runs)"))?;
    let mean = rates.iter().sum::<f64>() / rates.len() as f64;
    let (min, max) = rates.iter().fold((f64::MAX, f64::MIN), |(lo, hi), r| (lo.min(*r), hi.max(*r)));
    let per_run = rates.iter().map(|r| format!("{r:.0}%")).collect::<Vec<_>>().join(", ");
    writeln!(table, "Pass rate per run: {per_run}; mean {mean:.1}%, min {min:.0}%, max {max:.0}%")?;
    seconds_all.sort_by(f64::total_cmp);
    let pick = |q: f64| seconds_all[((seconds_all.len() - 1) as f64 * q).round() as usize];
    writeln!(table, "Seconds per case: median {:.1}, p90 {:.1}, max {:.1}", pick(0.5), pick(0.9), pick(1.0))?;
    writeln!(table, "Reasoning rubric (keyword criteria, brief cases): {}/{} met", rubric_all.0, rubric_all.1)?;
    table.push_str(&answers);
    Ok((table, failed))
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
        assert_eq!(cases.len(), 27);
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
    fn every_case_passes_the_scripted_replay() {
        let (ctx, cases) = (crate::data::test_ctx(), cases().unwrap());
        let mut replies = Replies::new();
        let mut pass =
            |case: &Case| assert_eq!(replay(ctx, &mut replies, case).unwrap(), Vec::<String>::new(), "{}", case.id);
        cases.iter().for_each(&mut pass);
    }

    #[test]
    fn the_edge_cases_hit_the_stops_they_name() {
        let ctx = crate::data::test_ctx();
        let call = |args: Value| -> Value { serde_json::from_str(&tools::call(ctx, "payback_screen", &args)).unwrap() };
        let args = |code: &str| json!({"airport": code, "capex_usd": 3e8, "added_annual_enplanements": 1e6, "target_payback_years": null});
        let capped = call(args("SNA"));
        assert!(capped["result"]["not_computed_because"].is_string() && capped["result"]["payback_years"].is_null());
        assert!(call(args("ZZZ"))["error"].as_str().unwrap().contains("unknown airport"));
        let thin = call(args("BGR"));
        assert!(thin["result"]["operating_margin"].as_f64().unwrap() < crate::payback::MIN_FILED_MARGIN);
        assert!(thin["result"]["payback_years"].is_null());
    }

    #[test]
    fn committed_truth_table_matches_the_snapshot() {
        let (table, unstated) = truth_table(crate::data::test_ctx(), &cases().unwrap()).unwrap();
        assert_eq!(unstated, 0);
        assert_eq!(table.replace("\r\n", "\n"), include_str!("../evals/truths.md").replace("\r\n", "\n"));
    }
}
