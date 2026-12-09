//! Stdin chat loop over the OpenAI Responses API. The key is read from the environment
//! and only ever sent as the request's bearer token: it is never printed or logged.
use std::io::{self, BufRead, Write};
use std::time::Duration;

use anyhow::{Context, Result, bail};
use reqwest::blocking::Client;
use serde_json::{Value, json};

use crate::model::Ctx;
use crate::{grounding, tools};

const URL: &str = "https://api.openai.com/v1/responses";
const DEFAULT_MODEL: &str = "gpt-6.2-sol"; // override with OPENAI_MODEL
const MAX_STEPS: usize = 8;
const MAX_MESSAGE_CHARS: usize = 4_000; // a question, not a document
const MAX_OUTPUT_TOKENS: u32 = 8_000;

pub const SYSTEM_PROMPT: &str = "\
You are an airport investment analyst's assistant. You help analysts judge where terminal and capacity \
investment at US airports is likely to pay off, using public US aviation data (BTS T-100 traffic, BTS On-Time \
performance, DOT fares, OurAirports runways, FAA Form 127 filings) through the tools provided. Answers are \
analysis support, not investment advice.

Scope
- Stay on US airport traffic, capacity, congestion, demand and investment analysis; decline anything else in \
one sentence. Never recommend buying, selling or funding a specific asset.
- When the data has nothing for a question, say so in a sentence or two, say what the data lacks and what you \
can do instead. Quote no figures then.

Numbers
- Every number you state must come from a tool result in this conversation. Do not compute new figures \
(differences, sums, projections); if no tool provides a figure, say so. Round sensibly (0.8172 -> 81.7%).
- Write a negative change with a minus sign or as a decline, never as plain growth. A figure the user gave that \
no tool confirms is the user's, not data: say so.
- Never invent costs: capex and added passengers come only from the user. Facts not in the data (planned \
expansions, airline news) may appear only as 'background to verify'.

Method
- Call the tools before answering any question about airport data. The analytic tools take exact IATA codes: \
when the user names an airport any other way ('LA', 'Santa Ana', 'Anchorage airport'), call resolve_airport \
first and say in the answer which airport you picked (code and name). If it returns several candidates, take \
the one the question clearly means (normally the first, the busiest) and name the alternatives, or ask when it \
is not clear (Portland: Oregon or Maine?). If it finds none, ask for a city name or a code.
- If a tool returns an error, correct the arguments once or say what is missing.
- Lead with the answer, then the evidence; be concise; use a markdown table to compare airports.
- Cite the sources and data period the tools report, the key assumptions (long-haul threshold, target load \
factor, score weights) and the main caveat.

By question type
- Terminal investment: screen, then score. Lead with terminal_fit_order as the shortlist and give the score \
order as its demand input, not a second answer. Say when a top-scoring airport shows \
potential_airfield_constraint (a terminal alone may not help), weak_demand_signal or insufficient_evidence; \
these are screening categories, not measured bottlenecks. Order: direct answer; evidence; potential binding \
constraint; investment implication; uncertainty and missing data; due diligence next.
- Any ranking: the score is 100 x the weighted sum of national percentiles; say which components drive the top \
airports. When the result reports a near tie, say the order depends on the weights; never call it stable.
- Profitability, payback, 'is it worth it': never claim a return from the score; use payback_screen. If it \
lists needs, ask the user for them. Give the payback with its range as an undiscounted screen on historical \
whole-airport averages, not a financing case. If not_computed_because is set, give no payback and quote the cap.
- Unmet demand: give the capacity headroom deficit against the target, the months above target and the target \
sensitivity. Rejected demand is not observable: the deficit is not travellers turned away.
- Long-haul share: quote the threshold, the denominator and the method the tool reports.
- Simple factual questions: give the figure with its period and caveats; do not force the investment structure.
";

struct Agent<'a> {
    ctx: &'a Ctx,
    http: Client,
    key: String,
    model: String,
    effort: Option<String>,
}

/// `function_call` items of a response as (call_id, name, arguments JSON text).
fn function_calls(response: &Value) -> Vec<(String, String, String)> {
    let items = response["output"].as_array().into_iter().flatten();
    let calls = items.filter(|item| item["type"] == "function_call");
    let text = |v: &Value| v.as_str().unwrap_or_default().to_string();
    calls.map(|c| (text(&c["call_id"]), text(&c["name"]), text(&c["arguments"]))).collect()
}

/// All `output_text` parts of the response's messages.
fn output_text(response: &Value) -> String {
    let items = response["output"].as_array().into_iter().flatten();
    let parts =
        items.filter(|item| item["type"] == "message").flat_map(|m| m["content"].as_array().into_iter().flatten());
    parts.filter(|p| p["type"] == "output_text").filter_map(|p| p["text"].as_str()).collect::<Vec<_>>().join("")
}

impl Agent<'_> {
    fn post(&self, input: Value, previous: Option<&str>) -> Result<Value> {
        let mut body = json!({
            "model": self.model, "input": input, "tools": tools::schemas(),
            "instructions": SYSTEM_PROMPT, "max_output_tokens": MAX_OUTPUT_TOKENS,
        });
        if let Some(id) = previous {
            body["previous_response_id"] = json!(id);
        }
        if let Some(effort) = &self.effort {
            body["reasoning"] = json!({"effort": effort});
        }
        // `without_url` keeps error text to the cause; headers are never part of a reqwest error.
        let sent = self.http.post(URL).bearer_auth(&self.key).json(&body).send();
        let response = sent.map_err(|e| anyhow::anyhow!("could not reach the model service: {}", e.without_url()))?;
        let status = response.status();
        let reply: Value = response.json().unwrap_or(Value::Null);
        if status.as_u16() == 401 {
            bail!("the model service rejected the API key (HTTP 401); check OPENAI_API_KEY");
        }
        if !status.is_success() {
            let detail = reply["error"]["message"].as_str().unwrap_or("no detail");
            bail!("the model service returned HTTP {}: {detail}", status.as_u16());
        }
        Ok(reply)
    }

    /// One model turn: run tool calls until the model writes text. Returns (text, response id) and
    /// appends every tool output to `outputs`.
    fn turn(&self, message: &str, mut previous: Option<String>, outputs: &mut Vec<String>) -> Result<(String, String)> {
        let mut input = json!([{"role": "user", "content": message}]);
        for _ in 0..MAX_STEPS {
            let response = self.post(input, previous.as_deref())?;
            let id = response["id"].as_str().context("the model reply has no id")?.to_string();
            let calls = function_calls(&response);
            if calls.is_empty() {
                let text = output_text(&response);
                if text.trim().is_empty() {
                    bail!("the model returned no text (status: {})", response["status"].as_str().unwrap_or("unknown"));
                }
                return Ok((text, id));
            }
            let mut results = Vec::new();
            for (call_id, name, arguments) in calls {
                let args = serde_json::from_str(&arguments).unwrap_or(Value::Null);
                eprintln!("  [tool] {name} {arguments}");
                let output = tools::call(self.ctx, &name, &args);
                results.push(json!({"type": "function_call_output", "call_id": call_id, "output": output}));
                outputs.push(output);
            }
            (input, previous) = (Value::Array(results), Some(id));
        }
        bail!("no answer after {MAX_STEPS} tool rounds; try a narrower question")
    }
}

pub fn chat(ctx: &Ctx) -> Result<()> {
    let env = |name: &str| std::env::var(name).ok().map(|v| v.trim().to_string()).filter(|v| !v.is_empty());
    let Some(key) = env("OPENAI_API_KEY") else {
        bail!("OPENAI_API_KEY is not set. Set it to chat, or run `airport brief` for the offline answers.");
    };
    let http = Client::builder().connect_timeout(Duration::from_secs(10)).timeout(Duration::from_secs(120)).build()?;
    let model = env("OPENAI_MODEL").unwrap_or_else(|| DEFAULT_MODEL.to_string());
    let agent = Agent { ctx, http, key, model, effort: env("OPENAI_REASONING_EFFORT") };
    println!("Airport investment agent ({}). Ask a question; `exit` to quit.", agent.model);

    // Session state: tool outputs and user messages of successful turns (a failed turn adds nothing).
    let (mut previous, mut evidence, mut asked): (Option<String>, Vec<String>, String) =
        (None, Vec::new(), String::new());
    loop {
        print!("\n> ");
        io::stdout().flush()?;
        let mut line = String::new();
        if io::stdin().lock().read_line(&mut line)? == 0 {
            break; // EOF
        }
        let question = line.trim();
        if question.is_empty() {
            continue;
        }
        if matches!(question.to_lowercase().as_str(), "exit" | "quit") {
            break;
        }
        if question.chars().count() > MAX_MESSAGE_CHARS {
            println!("That message is too long (limit {MAX_MESSAGE_CHARS} characters).");
            continue;
        }
        let mut outputs = evidence.clone();
        let user = format!("{asked}\n{question}");
        let answer = agent.turn(question, previous.clone(), &mut outputs).and_then(|(text, id)| {
            let missing = grounding::ungrounded(&text, &outputs, &user);
            if missing.is_empty() {
                return Ok((text, id, missing));
            }
            eprintln!("  [grounding] not in any tool result: {}; asking for a revision", missing.join(", "));
            let revise = format!(
                "These numbers in your answer are not in any tool result: {}. Rewrite the answer using only \
                 numbers that tool results give (call a tool if one provides the figure), and drop the rest.",
                missing.join(", ")
            );
            let (text, id) = agent.turn(&revise, Some(id), &mut outputs)?;
            let missing = grounding::ungrounded(&text, &outputs, &user);
            Ok((text, id, missing))
        });
        match answer {
            Ok((text, id, missing)) => {
                println!("\n{text}");
                if !missing.is_empty() {
                    println!(
                        "\nWARNING: these numbers are not in any tool result and are unverified: {}",
                        missing.join(", ")
                    );
                }
                (previous, evidence, asked) = (Some(id), outputs, user);
            }
            Err(error) => println!("\nSorry, that failed: {error}"),
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_function_calls_and_text_from_a_response() {
        let response = json!({"id": "resp_1", "output": [
            {"type": "reasoning", "summary": []},
            {"type": "function_call", "call_id": "call_1", "name": "airport_kpis", "arguments": "{\"airport\":\"BOS\"}"},
            {"type": "message", "content": [{"type": "output_text", "text": "Hello "}, {"type": "refusal"}, {"type": "output_text", "text": "there"}]},
        ]});
        assert_eq!(
            function_calls(&response),
            [("call_1".to_string(), "airport_kpis".to_string(), "{\"airport\":\"BOS\"}".to_string())]
        );
        assert_eq!(output_text(&response), "Hello there");
        assert!(function_calls(&json!({})).is_empty() && output_text(&json!({})).is_empty());
    }

    #[test]
    fn the_prompt_keeps_the_core_rules() {
        for rule in [
            "must come from a tool result",
            "Never invent costs",
            "terminal_fit_order",
            "Cite the sources",
            "what the data lacks",
            "call resolve_airport",
            "which airport you picked",
        ] {
            assert!(SYSTEM_PROMPT.contains(rule), "{rule}");
        }
    }
}
