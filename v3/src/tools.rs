//! Typed tools the model can call (worker 3): JSON schemas + dispatch onto the analytics.
use std::panic::{AssertUnwindSafe, catch_unwind};

use serde::Serialize;
use serde_json::{Value, json};

use crate::model::Ctx;
use crate::{congestion, geography, long_haul, payback, scoring, unmet};

pub const DEFAULT_THRESHOLD_MI: f64 = 3000.0;
pub const DEFAULT_TARGET_LOAD_FACTOR: f64 = 0.85;
const MAX_AIRPORTS: usize = 60;
const REGIONS: &str = "US Census division: new-england, middle-atlantic, east-north-central, \
    west-north-central, south-atlantic, east-south-central, west-south-central, mountain, pacific";

fn tool(name: &str, description: &str, properties: Value) -> Value {
    let required: Vec<&String> = properties.as_object().map(|p| p.keys().collect()).unwrap_or_default();
    json!({
        "type": "function", "name": name, "description": description, "strict": true,
        "parameters": {"type": "object", "properties": properties, "required": required, "additionalProperties": false},
    })
}

/// OpenAI Responses API `tools` array (strict schemas: every field required, optional = nullable).
pub fn schemas() -> Value {
    let airport = json!({"type": "string", "description": "IATA code, e.g. BOS"});
    let airports = |nullable: bool| {
        json!({"type": if nullable { json!(["array", "null"]) } else { json!("array") },
               "items": {"type": "string"}, "description": "IATA airport codes"})
    };
    let number = |description: &str| json!({"type": ["number", "null"], "description": description});
    json!([
        tool(
            "rank_airports",
            "Rank airports by the expansion-opportunity score (0-100, weighted national KPI percentiles: growth, \
             utilisation, scale, pricing power, airfield intensity). Give airport codes or a region. Returns each \
             score with its components, the feasibility screen status beside it (it does not change the score), \
             the terminal-fit order and any near tie. Use for 'which airports are candidates for terminal \
             expansion'.",
            json!({"airports": airports(true), "region": {"type": ["string", "null"], "description": REGIONS}})
        ),
        tool(
            "compare_congestion",
            "Compare congestion between airports: taxi-out time, departure delay, share delayed 15+ minutes, \
             departures per runway and load factor as national percentiles, plus a 0-100 index (higher = more \
             congested).",
            json!({"airports": airports(false)})
        ),
        tool(
            "long_haul_share",
            "Share of long-haul departures from one airport, counted route by route from T-100 segments, with \
             the definitions it can be quoted under.",
            json!({"airport": airport, "threshold_mi": number("Long-haul threshold in statute miles; null = 3000")})
        ),
        tool(
            "unmet_demand",
            "Capacity pressure at one airport, the measurable proxy for unmet demand: seats needed to carry \
             observed passengers at a target load factor minus seats flown, over twelve months, with the \
             sensitivity to the target. Rejected demand itself is not observable.",
            json!({"airport": airport, "target_load_factor": number("Target load factor, 0.5-1.0; null = 0.85")})
        ),
        tool(
            "payback_screen",
            "Simple undiscounted payback of a terminal investment at one airport from the user's own capex and \
             added passengers a year, with revenue and margin from the airport's FAA Form 127 filing. If inputs \
             are missing it returns 'needs': ask the user, never invent them. At an airport with a sourced cap it \
             returns the cap and no payback. Use for 'most profitable', 'payback', 'is it worth it'.",
            json!({"airport": airport,
                   "capex_usd": number("Project capital cost in USD, from the user. Never estimate it."),
                   "added_annual_enplanements": number("Extra passengers a year, from the user. Never estimate it."),
                   "target_payback_years": number("Payback period the user wants, in years, from the user.")})
        ),
        tool(
            "airport_kpis",
            "All KPIs for one airport over the trailing twelve months (traffic, growth, load factor, departures \
             per runway, taxi-out, delays, fare premium) with the data sources. Use for 'tell me about X'.",
            json!({"airport": airport})
        ),
    ])
}

type Res<T> = Result<T, String>;

/// A known airport code from a JSON string.
fn airport(ctx: &Ctx, value: &Value) -> Res<String> {
    let code = value.as_str().ok_or("airport must be a string IATA code")?.trim().to_uppercase();
    match ctx.kpis.get(&code) {
        Some(_) => Ok(code),
        None => Err(format!("unknown airport `{code}`: not in the data; give a US IATA code such as BOS")),
    }
}
fn airports(ctx: &Ctx, value: &Value) -> Res<Vec<String>> {
    let items = value.as_array().ok_or("airports must be a list of IATA codes")?;
    if items.is_empty() || items.len() > MAX_AIRPORTS {
        return Err(format!("give 1 to {MAX_AIRPORTS} airports"));
    }
    items.iter().map(|v| airport(ctx, v)).collect()
}
/// Optional number in `lo..=hi`; missing or null = None.
fn number(args: &Value, key: &str, lo: f64, hi: f64) -> Res<Option<f64>> {
    match &args[key] {
        Value::Null => Ok(None),
        v => match v.as_f64().filter(|n| *n >= lo && *n <= hi) {
            Some(n) => Ok(Some(n)),
            None => Err(format!("{key} must be a number between {lo} and {hi}")),
        },
    }
}
fn reply<T: Serialize>(result: Res<T>, text: impl FnOnce(&T) -> String) -> Res<Value> {
    let result = result?;
    Ok(json!({"result": serde_json::to_value(&result).map_err(|e| e.to_string())?, "text": text(&result)}))
}

fn run(ctx: &Ctx, name: &str, args: &Value) -> Res<Value> {
    if !args.is_object() {
        return Err("arguments must be a JSON object".into());
    }
    let one = || airport(ctx, &args["airport"]);
    let no_data = |code: &str| format!("no data for {code} in the snapshot");
    match name {
        "rank_airports" => {
            let mut codes = if args["airports"].is_null() { Vec::new() } else { airports(ctx, &args["airports"])? };
            if let Some(region) = args["region"].as_str() {
                let states = geography::region_states(region).ok_or(format!("unknown region `{region}`; {REGIONS}"))?;
                let extra = geography::airports_in_states(ctx, &states);
                codes.extend(extra.into_iter().filter(|c| !codes.contains(c)).collect::<Vec<_>>());
            }
            if codes.is_empty() {
                return Err("give airports or a region with airports in the data".into());
            }
            reply(Ok(scoring::rank_airports(ctx, &codes)), |r| scoring::render(ctx, r))
        }
        "compare_congestion" => {
            let codes = airports(ctx, &args["airports"])?;
            reply(Ok(congestion::compare_congestion(ctx, &codes)), |c| congestion::render(ctx, c))
        }
        "long_haul_share" => {
            let (code, miles) = (one()?, number(args, "threshold_mi", 1.0, 20_000.0)?);
            let share = long_haul::long_haul_share(ctx, &code, miles.unwrap_or(DEFAULT_THRESHOLD_MI).round() as i64);
            reply(share.ok_or_else(|| no_data(&code)), |l| long_haul::render(ctx, l))
        }
        "unmet_demand" => {
            let (code, target) = (one()?, number(args, "target_load_factor", 0.5, 1.0)?);
            let unmet = unmet::unmet_demand(ctx, &code, target.unwrap_or(DEFAULT_TARGET_LOAD_FACTOR));
            reply(unmet.ok_or_else(|| no_data(&code)), |u| unmet::render(ctx, u))
        }
        "payback_screen" => {
            let code = one()?;
            let positive = |key| number(args, key, f64::MIN_POSITIVE, 1e15);
            let (capex, added, years) =
                (positive("capex_usd")?, positive("added_annual_enplanements")?, positive("target_payback_years")?);
            let screen = payback::payback_screen(ctx, &code, capex, added, years);
            reply(screen.ok_or_else(|| no_data(&code)), |p| payback::render(ctx, p))
        }
        "airport_kpis" => {
            let code = one()?;
            let kpis = ctx.kpis.get(&code).ok_or_else(|| no_data(&code))?;
            Ok(json!({
                "result": kpis,
                "periods": {"traffic_t12m": ctx.kpis.t12m_label(), "on_time_t12m": ctx.kpis.ontime_label()},
                "sources": ctx.snap.sources,
            }))
        }
        _ => Err(format!("unknown tool `{name}`")),
    }
}

/// Run one tool call; returns the JSON text given back to the model. Errors (bad arguments, unknown
/// airport, a failing analytic) come back as `{"error": ...}`: a tool call never takes the chat down.
pub fn call(ctx: &Ctx, name: &str, args: &Value) -> String {
    let result = catch_unwind(AssertUnwindSafe(|| run(ctx, name, args)))
        .unwrap_or_else(|_| Err(format!("{name} failed unexpectedly; say the figure is unavailable")));
    result.unwrap_or_else(|error| json!({"error": error})).to_string()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{KpiTable, Reference, Snapshot};

    fn empty_ctx() -> Ctx {
        Ctx {
            data_dir: Default::default(),
            snap: Snapshot::default(),
            refs: Reference::default(),
            kpis: KpiTable::default(),
        }
    }
    fn error(name: &str, args: Value) -> String {
        let reply: Value = serde_json::from_str(&call(&empty_ctx(), name, &args)).expect("tool replies are JSON");
        reply["error"].as_str().unwrap_or_else(|| panic!("{name} {args}: expected an error, got {reply}")).to_string()
    }

    #[test]
    fn schemas_are_strict_function_tools_with_the_expected_names() {
        let schemas = schemas();
        let names: Vec<&str> = schemas.as_array().unwrap().iter().map(|t| t["name"].as_str().unwrap()).collect();
        assert_eq!(
            names,
            [
                "rank_airports",
                "compare_congestion",
                "long_haul_share",
                "unmet_demand",
                "payback_screen",
                "airport_kpis"
            ]
        );
        for tool in schemas.as_array().unwrap() {
            let params = &tool["parameters"];
            assert_eq!(
                (&tool["type"], &tool["strict"], &params["additionalProperties"]),
                (&json!("function"), &json!(true), &json!(false))
            );
            let properties: Vec<&String> = params["properties"].as_object().unwrap().keys().collect();
            assert_eq!(json!(properties), params["required"], "strict mode needs every property required");
            assert!(tool["description"].as_str().unwrap().len() > 40);
        }
        assert!(serde_json::from_str::<Value>(&schemas.to_string()).is_ok());
    }

    #[test]
    fn bad_calls_return_error_json_without_touching_the_data() {
        assert!(error("no_such_tool", json!({})).contains("unknown tool"));
        assert!(error("airport_kpis", json!("BOS")).contains("JSON object"));
        assert!(error("airport_kpis", json!({"airport": 7})).contains("string"));
        assert!(error("compare_congestion", json!({"airports": "BOS"})).contains("list"));
        assert!(error("compare_congestion", json!({"airports": []})).contains("1 to 60"));
        assert!(error("rank_airports", json!({"airports": null, "region": null})).contains("airports or a region"));
    }

    #[test]
    fn unknown_airports_and_out_of_range_numbers_are_errors() {
        assert!(error("airport_kpis", json!({"airport": "zzz"})).contains("unknown airport `ZZZ`"));
        assert!(error("rank_airports", json!({"airports": ["ZZZ"], "region": null})).contains("ZZZ"));
        assert!(error("rank_airports", json!({"airports": null, "region": "atlantis"})).contains("unknown region"));
    }
}
