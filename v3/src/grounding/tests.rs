//! Grounding checker tests: extraction, units, signs, precision and user-supplied numbers.
use serde_json::json;

use super::*;

fn check(text: &str, items: Value) -> Grounding {
    let (numbers, whole) = evidence(items.as_array().unwrap());
    check_pools(text, &Pool::new(&numbers, &whole), &Pool::new(&[], &[]))
}
fn values(text: &str) -> Vec<f64> {
    extract_numbers(text).iter().filter(|m| !m.ignored).map(|m| m.value).collect()
}

#[test]
fn extraction_handles_units_formats_and_ignore_rules() {
    let cases: [(&str, &[f64]); 21] = [
        ("20,984,982 passengers", &[20_984_982.0]),
        ("load factor 81.7% or 81.7 percent, up 2.5 pp", &[81.7, 81.7, 2.5]),
        ("about 67k seats, 21M or 21.0 million passengers", &[67_000.0, 21e6, 21e6]),
        ("$1.2B programme, 2 bn", &[1.2e9, 2e9]),
        ("growth of -1.9% or \u{2212}1.9%", &[-1.9, -1.9]),
        ("the 87th percentile, index 66.4 / 100, 0.817, a 5% weight", &[87.0, 66.4, 100.0, 0.817, 5.0]),
        ("5% and 3.5 and 10,000", &[5.0, 3.5, 10_000.0]),
        ("2,019 flights and 2019% and 2019.5", &[2019.0, 2019.0, 2019.5]),
        ("source https://bts.gov/a/77 gives 81.7%", &[81.7]),
        ("999,999,999,999,999 and 123456789012345.1234567891", &[999_999_999_999_999.0, 123_456_789_012_345.13]),
        ("T-100 2025-09 to 2026-08", &[]),
        ("On-Time 2025-10-01", &[]),
        ("in 2019 and 2026", &[]),
        ("the top 3 airports, 5 indicators, 12 months", &[]),
        ("1. BGR\n2. BOS", &[]),
        ("Q3 and B737 and I-95", &[]),
        ("3x the volume", &[]),
        ("see https://example.com/v2/2019/table-123?id=4567 and http://x.io:8080", &[]),
        (&format!("1{0} passengers and 1{0}.5 and 9{1}", "0".repeat(400), ",999".repeat(200)), &[]),
        ("SFO has 5 runways", &[5.0]),
        ("a **1.9%** traffic decline", &[-1.9]),
    ];
    for (text, expected) in cases {
        let got = values(text);
        assert_eq!(got.len(), expected.len(), "{text}");
        assert!(got.iter().zip(expected).all(|(g, e)| (g - e).abs() <= e.abs() * 1e-9), "{text}: {got:?}");
    }
}

#[test]
fn grounding_cases() {
    let growth = json!([{"growth_yoy": -0.0187}]);
    let cases = [
        // Fractions match percents at the shown precision; 0 and 1 only when written as fractions.
        ("Load factor 81.7%.", json!([{"load_factor": 0.81724}]), true),
        ("Load factor 82%.", json!([{"load_factor": 0.81724}]), true),
        ("Load factor 81.9%.", json!([{"load_factor": 0.81724}]), false),
        ("Target 0.85.", json!([{"note": "85% ceiling"}]), true),
        ("0.0% of departures", json!([{"share": 0.0}]), true),
        ("a 100% target", json!([{"text": "vs target 100%"}]), true),
        ("37% of departures", json!([{"share": 0.0, "n": 1}]), false),
        ("about 100 departures", json!([{"rank": 1}]), false),
        ("a 100% load factor", json!([{"rank": 1, "runways": 0}]), false),
        ("0% of departures", json!([{"rank": 1, "runways": 0}]), false),
        ("100 departures", json!([{"rank": 1, "share": 1.0}]), false),
        ("a 100% load factor", json!([{"load_factor": 1.0}]), true),
        // Exact counts; trailing zeros round within 2%; scaled numbers at their precision.
        ("67,382 seats", json!([{"seat_shortfall": 67_382}]), true),
        ("67,392 seats", json!([{"seat_shortfall": 67_382}]), false),
        ("about 400 departures", json!([{"extra_departures": 396}]), true),
        ("about 500 departures", json!([{"extra_departures": 396}]), false),
        ("about 21,000,000 passengers", json!([{"passengers": 20_984_982}]), true),
        ("21M passengers", json!([{"passengers": 20_984_982}]), true),
        ("21.0 million", json!([{"passengers": 20_984_982}]), true),
        ("20.5 million", json!([{"passengers": 20_984_982}]), false),
        // Signs: decline wording is negative, comparisons accept either sign.
        ("growth of -1.9%", growth.clone(), true),
        ("a decline of 1.9%", growth.clone(), true),
        ("a decrease of 1.9%", growth.clone(), true),
        ("passengers fell 1.9%", growth.clone(), true),
        ("1.9% below the year before", growth.clone(), true),
        ("a 1.9% traffic decline", growth.clone(), true),
        ("traffic fell **1.9%**", growth.clone(), true),
        ("growth of 1.9%", growth.clone(), false),
        ("growth of +1.9%", growth, false),
        ("a decline of 5.2%", json!([{"growth_yoy": 0.052}]), false),
        ("81.7%, below the 85% target", json!([{"lf": 0.817, "t": 0.85}]), true),
        ("4.4% below 2019", json!([{"vs_2019": -0.0436}]), true),
        // Ratios match percents, counts do not; ordinal percentiles are percents.
        ("load factor 85%", json!([{"load_factor": 0.85}]), true),
        ("load factor 85%", json!([{"passengers": 85}]), false),
        ("85 passengers", json!([{"passengers": 85}]), true),
        ("the 87th percentile", json!([{"percentile": 0.8706}]), true),
        ("the 87th percentile", json!([{"rank": 87}]), false),
        // Other ordinals are ranks: whole numbers, and a small one is not checked.
        ("SFO ranks 1st.", json!([{"rank": 1}]), true),
        ("SFO ranks 2nd overall.", json!([{"score": 61.2}]), true),
        ("PWM ranks 120th of 400.", json!([{"rank": 120, "of": 400}]), true),
        ("PWM ranks 120th of 400.", json!([{"rank": 12, "of": 400}]), false),
        // A rank in tool text ("100th") is not a fraction, so it does not admit 100%.
        ("a 100% load factor", json!([{"text": "ranked 100th"}]), false),
        ("a 100% load factor", json!([{"text": "load factor 100 percent"}]), true),
        ("SFO has 5 runways.", json!([{"runways": 4}]), false),
        ("SFO has 4 runways.", json!([{"runways": 4}]), true),
    ];
    for (text, evidence, grounded) in cases {
        assert_eq!(check(text, evidence).unsupported.is_empty(), grounded, "{text}");
    }
}

#[test]
fn evidence_includes_numbers_inside_text() {
    let evidence = json!([{"method": "at least 100,000 passengers", "share": 0.817, "ok": true}, ["85%", 3]]);
    assert_eq!(evidence_numbers(evidence.as_array().unwrap()), [0.817, 0.85, 3.0, 100_000.0]);
}

#[test]
fn derived_numbers_are_flagged_once_and_huge_strings_are_safe() {
    let result = check("LAX scores 66.4, 12.8 points above SNA's 53.6.", json!([{"index": 66.4}, {"index": 53.6}]));
    assert_eq!((result.unsupported, result.checked), (vec!["12.8".to_string()], 3));
    let result = check("99.9% and again 99.9%", json!([]));
    assert_eq!((result.unsupported, result.checked), (vec!["99.9%".to_string()], 2));
    assert_eq!(check("No data for that airport.", json!([])), Grounding::default());
    let huge = format!("1{}", "0".repeat(400));
    assert_eq!(check(&format!("Answer: {huge} and {}%", "9".repeat(5000)), json!([huge])), Grounding::default());
}

#[test]
fn numbers_from_the_user_pass_but_are_not_verified() {
    let said = evidence_numbers(&[json!("2,500 miles")]);
    let result = check_grounding("At a 2,500 mile threshold...", &[], &said);
    assert_eq!((result.user_supplied, result.unsupported), (vec!["2,500".to_string()], vec![]));
    let tools = evidence_numbers(&[json!({"load_factor": 0.8165})]);
    let said = evidence_numbers(&[json!("I read SFO's load factor is 95%")]);
    let result = check_grounding("SFO's load factor is 95%, and 81.7% in the data.", &tools, &said);
    assert_eq!((result.user_supplied, result.unsupported), (vec!["95%".to_string()], vec![]));
    let result = ungrounded("100% on time", &[r#"{"rank":1}"#.to_string()], "is it 100% on time?");
    assert_eq!((result.unsupported, result.user_supplied), (vec![], vec!["100%".to_string()]));
    let result = ungrounded("100% on time", &[r#"{"rank":1}"#.to_string()], "rank 1?");
    assert_eq!(result.unsupported, ["100%"]);
    let outputs = [r#"{"result":{"load_factor":0.8172},"text":"threshold 3,000 miles"}"#.to_string()];
    let answer = "Load factor 81.7% at 3,000 miles and 2,500 miles; 99,999 made up.";
    let result = ungrounded(answer, &outputs, "And at 2,500 miles?");
    assert_eq!((result.unsupported, result.user_supplied), (vec!["99,999".to_string()], vec!["2,500".to_string()]));
}

#[test]
fn states_finds_a_tool_number_at_its_shown_precision() {
    assert!(states("Load factor 81.7% over 67,382 seats", 0.8172) && states("67,382 seats", 67_382.0));
    assert!(!states("Load factor 75%", 0.8172) && !states("No figure.", 67_382.0));
}
