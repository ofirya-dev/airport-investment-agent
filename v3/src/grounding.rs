//! Runtime number-grounding check (hand-written scanner, no regex crate). Every figure in an answer
//! (`$`, sign, thousands commas, decimals, `%`/`pp`/`k`/`M`/`bn` units) must match a tool-result number,
//! including numbers inside tool text, within half a unit of its last shown digit (trailing zeros of a
//! whole number round within 2%). Percentages match fractions x 100; 0/1 only when written as fractions.
//! Ignored: URLs, `YYYY-MM[-DD]` dates, years 1900-2100, unit-less whole numbers <= 12 (except facility
//! counts), tokens glued to letters. Decline wording makes a number negative; a comparison word accepts
//! either sign. Numbers only the user wrote pass as user-supplied.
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
        // An ordinal is a percentile only when it says so ("87th percentile"); else a rank ("1st").
        let percentile = m.ordinal && after.trim_start().starts_with("percentile");
        let small = whole && magnitude <= SMALL_COUNT_MAX && !fact_count && !percentile;
        out.push(Mention {
            raw: original[p..m.end].iter().collect::<String>().trim().to_string(),
            value,
            tolerance: tolerance(&m.digits, scale, magnitude),
            ignored: glued || year || small,
            percent: percentile || matches!(m.unit.as_str(), "%" | "percent" | "pp" | "percentage points"),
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
                    // Only an explicit percentage (0%, 100%) admits a whole 0 or 1 as a fraction.
                    let ordinal = ["st", "nd", "rd", "th"].iter().any(|x| m.raw.ends_with(x));
                    whole.extend(Some(value).filter(|v| m.percent && !ordinal && v.fract() == 0.0 && v.abs() <= 1.0));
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

/// All finite numbers in tool results, signed; percentages in text as fractions.
pub fn evidence_numbers(items: &[Value]) -> Vec<f64> {
    evidence(items).0
}

/// Flag numbers in `text` not among `tools`. Numbers found only in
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
mod tests;
