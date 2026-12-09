//! Runtime number-grounding check, hand-written scanning without a regex crate.
//!
//! 1. Extraction: digits with optional thousands commas and decimals, optional leading `$` or sign,
//!    optional unit (`%`/`percent`/`pp`, `k`/`thousand`, `M`/`million`, `B`/`bn`/`billion`).
//!    Ordinal endings (`87th`) are dropped. At most 15 digits before and 10 after the point.
//! 2. Ignored: URL tokens (anything with `://`); `YYYY-MM[-DD]` dates; plain years 1900-2100; whole numbers up to 12 without a unit
//!    (except counts of runways/gates/terminals/airlines/carriers); numbers glued to letters (`T-100`).
//! 3. Sign: negative with a minus sign or next to decline wording; next to a comparison word
//!    (`5% below 2019`) either sign matches.
//! 4. Evidence: every number in the tool results, including numbers inside their text; a percentage
//!    in text is kept as a fraction. Numbers only the user wrote pass as user-supplied.
//! 5. Units: a percentage (or ordinal percentile) matches only a fraction x 100; 0 and 1 count as
//!    fractions only when the evidence wrote them as one (JSON `1.0`, text `100%`), never a count `1`.
//!    A plain number matches the evidence as is, or a non-whole fraction x 100.
//! 6. Precision: half a unit of the last shown digit; trailing zeros of a whole number count as
//!    rounding, capped at 2% of the value.
use serde_json::Value;

const SMALL_COUNT_MAX: f64 = 12.0;
const RATIO_MAX: f64 = 10.0;
const ROUNDING_CAP: f64 = 0.02;
const UNITS: [&str; 9] = ["%", "percentage points", "percent", "pp", "thousand", "million", "billion", "bn", "mn"];
const DECLINE_NOUNS: [&str; 5] = ["decline", "decrease", "drop", "fall", "reduction"];
const DECLINE_VERBS: [&str; 6] = ["fell", "dropped", "declined", "decreased", "shrank", "down"];
const COMPARISONS: [&str; 5] = ["below", "lower", "less", "fewer", "under"];
const FACTS: [&str; 10] =
    ["runways", "runway", "gates", "gate", "terminals", "terminal", "airlines", "airline", "carriers", "carrier"];

#[derive(Debug, Clone, PartialEq)]
pub struct Mention {
    pub raw: String,
    pub value: f64, // signed, units applied (21M -> 21_000_000; 81.7% -> 81.7; fell 5% -> -5)
    pub tolerance: f64,
    pub ignored: bool,
    pub percent: bool,
    pub either_sign: bool,
}

#[derive(Debug, Default, PartialEq)]
pub struct Grounding {
    pub unsupported: Vec<String>,
    pub user_supplied: Vec<String>,
    pub checked: usize,
}

fn word(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}
fn at(t: &[char], i: usize) -> char {
    t.get(i).copied().unwrap_or('\0')
}
fn run(t: &[char], i: usize) -> usize {
    t.iter().skip(i).take_while(|c| c.is_ascii_digit()).count()
}
/// `s` starts with one of `words`, followed by a word boundary.
fn starts_word(s: &str, words: &[&str]) -> bool {
    words.iter().any(|w| s.strip_prefix(w).is_some_and(|r| !r.starts_with(word)))
}
fn ends_word(s: &str, words: &[&str]) -> bool {
    words.iter().any(|w| s.strip_suffix(w).is_some_and(|r| !r.ends_with(word)))
}
/// "a decline of", "fell", "dropped by" right before the number.
fn decline_before(s: &str) -> bool {
    let s = s.trim_end();
    let spaced = |w: &str| s.strip_suffix(w).filter(|r| r.ends_with(char::is_whitespace));
    spaced("of").is_some_and(|r| ends_word(r.trim_end(), &DECLINE_NOUNS))
        || ends_word(spaced("by").map_or(s, str::trim_end), &DECLINE_VERBS)
}
/// "decline" right after the number; one word may come between ("1.9% traffic decline").
fn decline_after(s: &str) -> bool {
    let s = s.trim_start();
    let rest = s.trim_start_matches(|c: char| c.is_ascii_lowercase() || c == '-');
    let after_word = rest.len() < s.len() && rest.starts_with(char::is_whitespace);
    starts_word(s, &DECLINE_NOUNS[..4]) || (after_word && starts_word(rest.trim_start(), &DECLINE_NOUNS[..4]))
}
fn comparison_after(s: &str) -> bool {
    let s = s.trim_start();
    starts_word(s.strip_prefix(',').unwrap_or(s).trim_start(), &COMPARISONS)
}

/// Blank out whitespace-separated tokens containing `://`: digits in URLs are not figures.
fn mask_urls(t: &mut [char]) {
    let mut start = 0;
    while start < t.len() {
        let end = (start..t.len()).find(|&j| t[j].is_whitespace()).unwrap_or(t.len());
        if t[start..end].windows(3).any(|w| w == [':', '/', '/']) {
            t[start..end].fill('#');
        }
        start = end + 1;
    }
}

/// Blank out `YYYY-MM` and `YYYY-MM-DD` so data periods are not read as numbers.
fn mask_dates(t: &mut [char]) {
    let digits = |t: &[char], i: usize, n: usize| (i..i + n).all(|j| at(t, j).is_ascii_digit());
    let mut i = 0;
    while i < t.len() {
        let century = matches!((t[i], at(t, i + 1)), ('1', '9') | ('2', '0'));
        if century && (i == 0 || !word(t[i - 1])) && digits(t, i, 4) && at(t, i + 4) == '-' && digits(t, i + 5, 2) {
            let full = at(t, i + 7) == '-' && digits(t, i + 8, 2) && !word(at(t, i + 10));
            let len = if full { 10 } else { 7 };
            if full || !word(at(t, i + 7)) {
                t[i..i + len].fill('#');
                i += len;
                continue;
            }
        }
        i += 1;
    }
}

struct Match {
    sign: Option<char>,
    digits: String,
    ordinal: bool,
    unit: String,
    end: usize,
}

/// One number token anchored at `p`.
fn number_at(t: &[char], p: usize) -> Option<Match> {
    if p > 0 && (word(t[p - 1]) || matches!(t[p - 1], '.' | ',')) {
        return None; // inside a word or another number
    }
    let sign = Some(t[p]).filter(|c| matches!(c, '-' | '+' | '\u{2212}'));
    let start = p + usize::from(sign.is_some()) + usize::from(at(t, p + usize::from(sign.is_some())) == '$');
    let mut e = start;
    if at(t, e) != '.' {
        let n = run(t, e);
        e += n;
        let mut groups = 0;
        while n <= 3 && groups < 4 && at(t, e) == ',' && run(t, e + 1) == 3 {
            e += 4;
            groups += 1;
        }
        if n == 0 || (groups == 0 && n > 15) {
            return None;
        }
    }
    if at(t, e) == '.' {
        let decimals = run(t, e + 1);
        if decimals > 10 || (decimals == 0 && e == start) {
            return None;
        }
        e += if decimals > 0 { 1 + decimals } else { 0 };
    }
    if matches!(at(t, e), ',' | '.') && at(t, e + 1).is_ascii_digit() {
        return None; // the number goes on: not one we read
    }
    let digits: String = t[start..e].iter().collect();
    let ordinal = matches!((at(t, e), at(t, e + 1)), ('s', 't') | ('n', 'd') | ('r', 'd') | ('t', 'h'));
    e += if ordinal { 2 } else { 0 };
    let gap = usize::from(at(t, e).is_whitespace());
    let tail: String = t.iter().skip(e + gap).take(18).collect();
    let unit = UNITS
        .iter()
        .find(|u| tail.starts_with(**u) && (**u == "%" || !word(at(t, e + gap + u.len()))))
        .map(|u| u.to_string())
        .or_else(|| {
            Some(at(t, e + gap)).filter(|c| "kKmMbB".contains(*c) && !word(at(t, e + gap + 1))).map(String::from)
        })
        .unwrap_or_default();
    e += if unit.is_empty() { 0 } else { gap + unit.len() };
    Some(Match { sign, digits, ordinal, unit: unit.to_lowercase(), end: e })
}

fn tolerance(digits: &str, scale: f64, value: f64) -> f64 {
    if let Some((_, decimals)) = digits.split_once('.') {
        return 0.5 * 10f64.powi(-(decimals.len() as i32)) * scale;
    }
    let plain = digits.replace(',', "");
    let zeros = if plain.trim_matches('0').is_empty() { 0 } else { plain.len() - plain.trim_end_matches('0').len() };
    (0.5 * scale).max((0.5 * 10f64.powi(zeros as i32) * scale).min(ROUNDING_CAP * value))
}

/// Every number in `text`, with the ignore rules applied (see the module doc).
pub fn extract_numbers(text: &str) -> Vec<Mention> {
    let original: Vec<char> = text.chars().collect();
    let mut t = original.clone();
    mask_urls(&mut t);
    mask_dates(&mut t);
    // Text around a number: markdown emphasis removed, lower case.
    let window = |from: usize, to: usize| -> String {
        let chars = t[from.min(t.len())..to.min(t.len())].iter().filter(|c| **c != '*');
        chars.flat_map(|c| if *c == '_' { ' ' } else { *c }.to_lowercase()).collect()
    };
    let (mut out, mut p) = (Vec::new(), 0);
    while p < t.len() {
        let Some(m) = number_at(&t, p) else {
            p += 1;
            continue;
        };
        let scale = match m.unit.as_str() {
            "k" | "thousand" => 1e3,
            "m" | "mn" | "million" => 1e6,
            "b" | "bn" | "billion" => 1e9,
            _ => 1.0,
        };
        let magnitude = m.digits.replace(',', "").parse::<f64>().unwrap_or(0.0) * scale;
        let (before, after) = (window(p.saturating_sub(34), p), window(m.end, m.end + 24));
        let negative = matches!(m.sign, Some('-' | '\u{2212}')) || decline_before(&before) || decline_after(&after);
        let value = if negative { -magnitude } else { magnitude };
        let whole = !m.digits.contains('.') && m.unit.is_empty();
        let fact_count = after.starts_with(char::is_whitespace) && starts_word(after.trim_start(), &FACTS);
        let glued = (p > 0 && (t[p - 1].is_alphabetic() || (t[p - 1] == '-' && p > 1 && t[p - 2].is_alphabetic())))
            || at(&t, m.end).is_alphabetic();
        let year = whole && !m.digits.contains(',') && (1900.0..=2100.0).contains(&value);
        let small = whole && magnitude <= SMALL_COUNT_MAX && !fact_count && !m.ordinal;
        out.push(Mention {
            raw: original[p..m.end].iter().collect::<String>().trim().to_string(),
            value,
            tolerance: tolerance(&m.digits, scale, magnitude),
            ignored: glued || year || small,
            percent: m.ordinal || matches!(m.unit.as_str(), "%" | "percent" | "pp" | "percentage points"),
            either_sign: !negative && m.sign.is_none() && comparison_after(&after),
        });
        p = m.end;
    }
    out
}

/// Numbers in tool results, plus the whole fractions (0 or 1) written as such: a JSON float
/// (`1.0`) or a text percentage (`100%`). An integer `1` is a count, not 100%.
fn evidence(items: &[Value]) -> (Vec<f64>, Vec<f64>) {
    fn visit(node: &Value, found: &mut Vec<f64>, whole: &mut Vec<f64>) {
        match node {
            Value::Number(n) => {
                let value = n.as_f64().filter(|f| f.is_finite());
                found.extend(value);
                whole.extend(value.filter(|f| n.is_f64() && f.fract() == 0.0 && f.abs() <= 1.0));
            }
            Value::String(s) => {
                for m in extract_numbers(s) {
                    let value = if m.percent { m.value / 100.0 } else { m.value };
                    found.push(value);
                    whole.extend(Some(value).filter(|v| m.percent && v.fract() == 0.0 && v.abs() <= 1.0));
                }
            }
            Value::Array(items) => items.iter().for_each(|c| visit(c, found, whole)),
            Value::Object(map) => map.values().for_each(|c| visit(c, found, whole)),
            _ => {}
        }
    }
    let (mut found, mut whole) = (Vec::new(), Vec::new());
    items.iter().for_each(|item| visit(item, &mut found, &mut whole));
    for list in [&mut found, &mut whole] {
        list.sort_by(f64::total_cmp);
        list.dedup();
    }
    (found, whole)
}

/// All finite numbers in tool results (values and numbers inside strings), signed; percentages in
/// text as fractions.
pub fn evidence_numbers(items: &[Value]) -> Vec<f64> {
    evidence(items).0
}

/// Evidence split by unit: numbers as written, and fractions shown as percentages.
struct Pool {
    plain: Vec<f64>,
    percents: Vec<f64>,
}

impl Pool {
    /// `whole` are the 0/1 values known to be fractions; they match only with '%' (0.0%, 100%).
    fn new(numbers: &[f64], whole: &[f64]) -> Pool {
        let fraction = |n: &&f64| n.abs() <= RATIO_MAX && n.fract() != 0.0;
        let scaled: Vec<f64> = numbers.iter().filter(fraction).map(|n| n * 100.0).collect();
        let plain = numbers.iter().chain(&scaled).copied().collect();
        Pool { plain, percents: scaled.into_iter().chain(whole.iter().map(|n| n * 100.0)).collect() }
    }
    fn supports(&self, m: &Mention) -> bool {
        let candidates = if m.percent { &self.percents } else { &self.plain };
        let near = |v: f64| candidates.iter().any(|c| (c - v).abs() <= m.tolerance + 1e-9 * v.max(1.0));
        near(m.value) || (m.either_sign && near(-m.value))
    }
}

/// Flag numbers in `text` not among `tools` (see [`evidence_numbers`]). Numbers found only in
/// `user` (the user's own messages) pass, listed as user-supplied rather than verified.
pub fn check_grounding(text: &str, tools: &[f64], user: &[f64]) -> Grounding {
    check_pools(text, &Pool::new(tools, &[]), &Pool::new(user, &[]))
}

fn check_pools(text: &str, tools: &Pool, given: &Pool) -> Grounding {
    let mut result = Grounding::default();
    for m in extract_numbers(text).iter().filter(|m| !m.ignored) {
        result.checked += 1;
        if !tools.supports(m) {
            let list = if given.supports(m) { &mut result.user_supplied } else { &mut result.unsupported };
            if !list.contains(&m.raw) {
                list.push(m.raw.clone());
            }
        }
    }
    result
}

/// Grounding of `answer` against the tool outputs (JSON text) and the user's own messages:
/// `unsupported` are in neither, `user_supplied` only in the user's messages.
pub fn ungrounded(answer: &str, tool_outputs: &[String], question: &str) -> Grounding {
    let parse = |s: &String| serde_json::from_str(s).unwrap_or_else(|_| Value::String(s.clone()));
    let evidence: Vec<Value> = tool_outputs.iter().map(parse).collect();
    let (tools, whole) = self::evidence(&evidence);
    let (user, user_whole) = self::evidence(&[Value::String(question.to_string())]);
    check_pools(answer, &Pool::new(&tools, &whole), &Pool::new(&user, &user_whole))
}

/// Whether `answer` states the tool number `value` at the precision it is shown (81.7% for 0.8172).
pub fn states(answer: &str, value: f64) -> bool {
    // `value` is a known tool number, so 0 or 1 here may be shown as 0% or 100%.
    let whole: &[f64] = if value.fract() == 0.0 && value.abs() <= 1.0 { &[value] } else { &[] };
    let pool = Pool::new(&[value], whole);
    extract_numbers(answer).iter().any(|m| !m.ignored && pool.supports(m))
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    fn check(text: &str, items: Value) -> Grounding {
        let (numbers, whole) = evidence(items.as_array().unwrap());
        check_pools(text, &Pool::new(&numbers, &whole), &Pool::new(&[], &[]))
    }
    fn ok(text: &str, evidence: Value) -> bool {
        check(text, evidence).unsupported.is_empty()
    }
    fn values(text: &str) -> Vec<f64> {
        extract_numbers(text).iter().filter(|m| !m.ignored).map(|m| m.value).collect()
    }

    #[test]
    fn extraction_handles_units_and_formats() {
        let cases: [(&str, &[f64]); 15] = [
            ("20,984,982 passengers", &[20_984_982.0]),
            ("load factor 81.7%", &[81.7]),
            ("81.7 percent", &[81.7]),
            ("up 2.5 pp", &[2.5]),
            ("about 67k seats", &[67_000.0]),
            ("21M passengers", &[21_000_000.0]),
            ("21.0 million passengers", &[21_000_000.0]),
            ("$1.2B programme", &[1_200_000_000.0]),
            ("2 bn", &[2_000_000_000.0]),
            ("growth of -1.9%", &[-1.9]),
            ("growth of \u{2212}1.9%", &[-1.9]),
            ("the 87th percentile", &[87.0]),
            ("index 66.4 / 100", &[66.4, 100.0]),
            ("0.817", &[0.817]),
            ("a 5% weight", &[5.0]),
        ];
        for (text, expected) in cases {
            let got = values(text);
            assert_eq!(got.len(), expected.len(), "{text}");
            assert!(got.iter().zip(expected).all(|(g, e)| (g - e).abs() <= e.abs() * 1e-9), "{text}: {got:?}");
        }
    }

    #[test]
    fn ignored_numbers() {
        for text in [
            "T-100 2025-09 to 2026-08",                    // dataset name and data period
            "On-Time 2025-10-01",                          // full date
            "in 2019 and 2026",                            // plain years
            "the top 3 airports, 5 indicators, 12 months", // small counts
            "1. BGR\n2. BOS",                              // list numbers
            "Q3 and B737 and I-95",                        // numbers glued to letters
            "3x the volume",                               // glued suffix
        ] {
            assert_eq!(values(text), Vec::<f64>::new(), "{text}");
        }
    }

    #[test]
    fn small_numbers_and_years_with_a_unit_commas_or_decimals_are_checked() {
        assert_eq!(values("5% and 3.5 and 10,000"), [5.0, 3.5, 10_000.0]);
        assert_eq!(values("2,019 flights and 2019% and 2019.5"), [2019.0, 2019.0, 2019.5]);
    }

    #[test]
    fn evidence_includes_numbers_inside_text() {
        let evidence = json!([
            {"method": "airports with at least 100,000 passengers", "share": 0.817, "ok": true},
            ["85%", 3]
        ]);
        // A percentage in text is kept as a fraction, the unit tool values use.
        assert_eq!(evidence_numbers(evidence.as_array().unwrap()), [0.817, 0.85, 3.0, 100_000.0]);
    }

    #[test]
    fn fraction_matches_percent_at_displayed_precision() {
        let evidence = json!([{"load_factor": 0.81724}]);
        assert!(ok("Load factor 81.7%.", evidence.clone()));
        assert!(ok("Load factor 82%.", evidence.clone()));
        assert_eq!(check("Load factor 81.9%.", evidence).unsupported, ["81.9%"]);
        // A percentage in the data matches a fraction in the answer.
        assert!(ok("Target 0.85.", json!([{"note": "85% ceiling"}])));
        // 0 and 1 are fractions too; other whole numbers are not.
        assert!(ok("0.0% of departures", json!([{"share": 0.0}])));
        assert!(ok("a 100% target", json!([{"text": "vs target 100%"}])));
        assert!(!ok("37% of departures", json!([{"share": 0.0, "n": 1}])));
        assert!(!ok("about 100 departures", json!([{"rank": 1}])));
    }

    #[test]
    fn a_count_of_one_or_zero_does_not_ground_100_or_0_percent() {
        // Nearly every tool output holds an integer 1 or 0 (a rank, a count); that is not 100% or 0%.
        assert!(!ok("a 100% load factor", json!([{"rank": 1, "runways": 0}])));
        assert!(!ok("0% of departures", json!([{"rank": 1, "runways": 0}])));
        assert!(!ok("100 departures", json!([{"rank": 1, "share": 1.0}])));
        // Written as a fraction (JSON float) or a text percentage, it does.
        assert!(ok("a 100% load factor", json!([{"load_factor": 1.0}])));
        assert!(ok("0% of departures", json!([{"cancelled_share": 0.0}])));
        let result = ungrounded("100% on time", &[r#"{"rank":1}"#.to_string()], "is it 100% on time?");
        assert_eq!((result.unsupported, result.user_supplied), (vec![], vec!["100%".to_string()]));
        let result = ungrounded("100% on time", &[r#"{"rank":1}"#.to_string()], "rank 1?");
        assert_eq!(result.unsupported, ["100%"]);
    }

    #[test]
    fn url_digits_are_not_numbers() {
        assert_eq!(values("see https://example.com/v2/2019/table-123?id=4567 and http://x.io:8080"), Vec::<f64>::new());
        assert_eq!(values("source https://bts.gov/a/77 gives 81.7%"), [81.7]);
    }

    #[test]
    fn exact_counts_must_match_and_trailing_zeros_round_within_two_percent() {
        let evidence = json!([{"seat_shortfall": 67_382}]);
        assert!(ok("67,382 seats", evidence.clone()));
        assert!(!ok("67,392 seats", evidence));
        let evidence = json!([{"extra_departures": 396, "passengers": 20_984_982}]);
        assert!(ok("about 400 departures", evidence.clone())); // 1% off
        assert!(ok("about 21,000,000 passengers", evidence.clone()));
        assert!(!ok("about 500 departures", evidence));
    }

    #[test]
    fn scaled_numbers_match_at_their_precision() {
        let evidence = json!([{"passengers": 20_984_982}]);
        assert!(ok("21M passengers", evidence.clone()));
        assert!(ok("21.0 million", evidence.clone()));
        assert!(!ok("20.5 million", evidence));
    }

    #[test]
    fn declines_match_negative_evidence() {
        for text in [
            "growth of -1.9%",
            "a decline of 1.9%",
            "a decrease of 1.9%",
            "passengers fell 1.9%",
            "1.9% below the year before",
            "a 1.9% traffic decline",
            "a **1.9%** traffic decline",
            "traffic fell **1.9%**",
        ] {
            assert!(ok(text, json!([{"growth_yoy": -0.0187}])), "{text}");
        }
    }

    #[test]
    fn the_wrong_direction_is_flagged() {
        for (text, growth) in [("growth of 1.9%", -0.0187), ("growth of +1.9%", -0.0187), ("a decline of 5.2%", 0.052)]
        {
            assert!(!ok(text, json!([{"growth_yoy": growth}])), "{text}");
        }
    }

    #[test]
    fn comparison_words_accept_either_sign() {
        assert!(ok("81.7%, below the 85% target", json!([{"lf": 0.817, "t": 0.85}])));
        assert!(ok("4.4% below 2019", json!([{"vs_2019": -0.0436}])));
    }

    #[test]
    fn ratios_match_percents_but_counts_do_not() {
        assert!(ok("load factor 85%", json!([{"load_factor": 0.85}])));
        assert!(!ok("load factor 85%", json!([{"passengers": 85}])));
        assert!(ok("85 passengers", json!([{"passengers": 85}])));
        // Ordinal percentiles match fractions.
        assert!(ok("the 87th percentile", json!([{"percentile": 0.8706}])));
        assert!(!ok("the 87th percentile", json!([{"rank": 87}])));
    }

    #[test]
    fn small_facility_counts_are_checked() {
        assert!(!ok("SFO has 5 runways.", json!([{"runways": 4}])));
        assert!(ok("SFO has 4 runways.", json!([{"runways": 4}])));
    }

    #[test]
    fn derived_numbers_are_flagged_and_listed_once() {
        let result = check("LAX scores 66.4, 12.8 points above SNA's 53.6.", json!([{"index": 66.4}, {"index": 53.6}]));
        assert_eq!((result.unsupported, result.checked), (vec!["12.8".to_string()], 3));
        let result = check("99.9% and again 99.9%", json!([]));
        assert_eq!((result.unsupported, result.checked), (vec!["99.9%".to_string()], 2));
        assert_eq!(check("No data for that airport.", json!([])), Grounding::default());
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
    }

    #[test]
    fn huge_numeric_strings_neither_crash_nor_count() {
        let huge = format!("1{}", "0".repeat(400));
        assert!(values(&format!("{huge} passengers and {huge}.5 and 9{}", ",999".repeat(200))).is_empty());
        let result = check(&format!("Answer: {huge} and {}%", "9".repeat(5000)), json!([huge]));
        assert_eq!(result, Grounding::default());
        // Longest accepted numbers.
        let longest = values("999,999,999,999,999 and 123456789012345.1234567891");
        assert_eq!(longest, [999_999_999_999_999.0, "123456789012345.1234567891".parse::<f64>().unwrap()]);
    }

    #[test]
    fn ungrounded_reads_tool_outputs_as_json_and_exempts_the_question() {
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
}
