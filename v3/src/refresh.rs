//! `airport refresh`: rebuild every snapshot table from its public source (Socrata portals for the API
//! tables, `files` for the rest) and re-stamp manifest.json. `--check` only compares the API tables' dates.
mod files;

use std::collections::BTreeSet;
use std::fs::{self, File};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use anyhow::{Context, Result, anyhow, bail};
use parquet::basic::{Compression, ZstdLevel};
use parquet::column::writer::ColumnWriterImpl;
use parquet::data_type::{BoolType, ByteArray, ByteArrayType, DataType, DoubleType, Int32Type, Int64Type};
use parquet::file::properties::WriterProperties;
use parquet::file::writer::SerializedFileWriter;
use parquet::schema::parser::parse_message_type;
use reqwest::blocking::{Client, RequestBuilder, Response};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

const USER_AGENT: &str = "airport-investment-agent/0.3 (research prototype; public data ingestion)";
/// Optional Socrata app token (raises rate limits; never required, never printed).
const TOKEN_ENV: &str = "SOCRATA_APP_TOKEN";
const PAGE: usize = 50_000;
const MAX_PAGES: usize = 200;
/// 2019 is the pre-pandemic baseline used for context.
const T100_FIRST_MONTH: &str = "2019-01-01";
const AIRFARE_QUARTERS: usize = 4;

/// Socrata field -> snapshot column. Socrata truncates long names, hence outbound_international_N.
const T100: [(&str, &str); 15] = [
    ("origin_airport_code", "airport"),
    ("reporting_month", "month"),
    ("total_departures", "departures"),
    ("total_passengers", "passengers"),
    ("total_seats", "seats"),
    ("total_distance_flight_sm", "avg_distance_mi"),
    ("total_freight_lbs", "freight_lbs"),
    ("domestic_departures", "dom_departures"),
    ("domestic_passengers", "dom_passengers"),
    ("domestic_seats", "dom_seats"),
    ("domestic_distance_flight", "dom_avg_distance_mi"),
    ("outbound_international", "intl_departures"),
    ("outbound_international_1", "intl_passengers"),
    ("outbound_international_seats", "intl_seats"),
    ("outbound_international_3", "intl_avg_distance_mi"),
];
const AIRFARE: [&str; 7] = ["year", "quarter", "airport_1", "airport_2", "nsmiles", "passengers", "fare"];

/// One typed Parquet column; `None` is null. A column is REQUIRED unless it holds a null.
#[derive(Debug, PartialEq)]
pub enum Col {
    Text(Vec<Option<String>>),
    Date(Vec<Option<i32>>),
    Int(Vec<Option<i32>>),
    Long(Vec<Option<i64>>),
    Real(Vec<Option<f64>>),
    Bool(Vec<Option<bool>>),
}
pub type Table = Vec<(&'static str, Col)>;

#[derive(Serialize, Deserialize)]
struct Manifest {
    built_at: String,
    tables: Vec<Entry>,
}

/// Field order is the order written to manifest.json.
#[derive(Serialize, Deserialize)]
struct Entry {
    table: String,
    title: String,
    url: String,
    kind: String,
    coverage: String,
    publisher: String,
    updated: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    supplementary: Option<bool>,
    file: String,
    rows: usize,
    sha256: String,
}

/// Days since 1970-01-01 for a civil date, and back (proleptic Gregorian).
fn days_from_civil(y: i32, m: i32, d: i32) -> i32 {
    let y = if m <= 2 { y - 1 } else { y };
    let (era, yoe) = (y.div_euclid(400), y.rem_euclid(400));
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    era * 146_097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719_468
}
fn civil_from_days(days: i64) -> (i64, i64, i64) {
    let z = days + 719_468;
    let (era, doe) = (z.div_euclid(146_097), z.rem_euclid(146_097));
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (yoe + era * 400 + i64::from(m <= 2), m, doy - (153 * mp + 2) / 5 + 1)
}
fn iso_date(unix: i64) -> String {
    let (y, m, d) = civil_from_days(unix.div_euclid(86_400));
    format!("{y:04}-{m:02}-{d:02}")
}

/// `2019-01-01T00:00:00.000` -> days since 1970-01-01.
fn parse_date(s: &str) -> Result<i32> {
    let part = |range| s.get(range).and_then(|p: &str| p.parse::<i32>().ok());
    match (part(0..4), part(5..7), part(8..10)) {
        (Some(y), Some(m), Some(d)) => Ok(days_from_civil(y, m, d)),
        _ => bail!("not a date: {s:?}"),
    }
}
/// An empty count means none (e.g. international columns at airports with no such service).
fn count(s: &str) -> i64 {
    s.parse().unwrap_or_else(|_| s.parse::<f64>().map_or(0, |v| v.round() as i64))
}
/// An empty number is unknown, not zero: keep it null.
fn real(s: &str) -> Option<f64> {
    s.parse().ok()
}

/// T-100 rows (fields in `T100` order) -> table sorted by airport, month, plus its coverage.
pub fn t100_table(mut rows: Vec<Vec<String>>) -> Result<(Table, String)> {
    rows.retain(|r| !r[0].is_empty());
    rows.sort_by(|a, b| (&a[0], &a[1]).cmp(&(&b[0], &b[1])));
    let months: BTreeSet<&str> = rows.iter().filter_map(|r| r[1].get(..7)).collect();
    let (first, last) = (months.first().context("T-100: no rows")?, months.last().unwrap_or(&""));
    let coverage = format!("{first} to {last} (monthly)");
    let mut table = Table::new();
    for (i, (_, name)) in T100.iter().enumerate() {
        let cells = rows.iter().map(|r| r[i].as_str());
        table.push((
            name,
            match *name {
                "airport" => Col::Text(cells.map(|c| Some(c.to_owned())).collect()),
                "month" => Col::Date(cells.map(|c| parse_date(c).map(Some)).collect::<Result<_>>()?),
                n if n.ends_with("avg_distance_mi") => Col::Real(cells.map(real).collect()),
                _ => Col::Long(cells.map(|c| Some(count(c))).collect()),
            },
        ));
    }
    Ok((table, coverage))
}

/// Airfare rows (fields in `AIRFARE` order) -> the latest four quarters, sorted, plus coverage.
pub fn airfare_table(rows: Vec<Vec<String>>) -> Result<(Table, String)> {
    let quarter = |r: &Vec<String>| -> Result<(i32, i32)> {
        Ok((r[0].parse().context("airfare: bad year")?, r[1].parse().context("airfare: bad quarter")?))
    };
    let mut keyed = rows.into_iter().map(|r| Ok((quarter(&r)?, r))).collect::<Result<Vec<_>>>()?;
    let quarters: BTreeSet<(i32, i32)> = keyed.iter().map(|(q, _)| *q).collect();
    let latest: Vec<(i32, i32)> = quarters.into_iter().rev().take(AIRFARE_QUARTERS).rev().collect();
    let (first, last) = (latest.first().context("airfare: no rows")?, latest.last().unwrap_or(&(0, 0)));
    let coverage = format!("{}-Q{} to {}-Q{} (quarterly, domestic)", first.0, first.1, last.0, last.1);
    keyed.retain(|(q, _)| latest.contains(q));
    keyed.sort_by(|(qa, a), (qb, b)| (qa, &a[2], &a[3]).cmp(&(qb, &b[2], &b[3])));
    let text = |i: usize| Col::Text(keyed.iter().map(|(_, r)| Some(r[i].clone())).collect());
    let num = |i: usize| Col::Real(keyed.iter().map(|(_, r)| real(&r[i])).collect());
    let table = vec![
        ("year", Col::Int(keyed.iter().map(|(q, _)| Some(q.0)).collect())),
        ("quarter", Col::Int(keyed.iter().map(|(q, _)| Some(q.1)).collect())),
        ("airport_1", text(2)),
        ("airport_2", text(3)),
        ("distance_mi", num(4)),
        ("passengers_per_day", num(5)),
        ("avg_fare_usd", num(6)),
    ];
    Ok((table, coverage))
}

/// Write one ZSTD row group with the snapshot's schema conventions; returns the row count.
pub fn write_parquet(path: &Path, table: &Table) -> Result<usize> {
    fn nulls<T>(v: &[Option<T>]) -> bool {
        v.iter().any(Option::is_none)
    }
    let mut fields = String::new();
    for (name, col) in table {
        let (null, kind) = match col {
            Col::Text(v) => (nulls(v), "BYTE_ARRAY {} (UTF8)"),
            Col::Date(v) => (nulls(v), "INT32 {} (DATE)"),
            Col::Int(v) => (nulls(v), "INT32 {} (INT_32)"),
            Col::Long(v) => (nulls(v), "INT64 {} (INT_64)"),
            Col::Real(v) => (nulls(v), "DOUBLE {}"),
            Col::Bool(v) => (nulls(v), "BOOLEAN {}"),
        };
        fields += &format!("{} {}; ", if null { "OPTIONAL" } else { "REQUIRED" }, kind.replace("{}", name));
    }
    let schema = Arc::new(parse_message_type(&format!("message duckdb_schema {{ {fields}}}"))?);
    let props = WriterProperties::builder().set_compression(Compression::ZSTD(ZstdLevel::default())).build();
    let mut writer = SerializedFileWriter::new(File::create(path)?, schema, Arc::new(props))?;
    let mut group = writer.next_row_group()?;
    let mut rows = 0;
    for (name, col) in table {
        let mut w = group.next_column()?.with_context(|| format!("no column writer for {name}"))?;
        rows = match col {
            Col::Text(v) => {
                let bytes: Vec<_> = v.iter().map(|s| s.as_deref().map(ByteArray::from)).collect();
                put::<ByteArrayType>(w.typed(), &bytes)?
            }
            Col::Date(v) | Col::Int(v) => put::<Int32Type>(w.typed(), v)?,
            Col::Long(v) => put::<Int64Type>(w.typed(), v)?,
            Col::Real(v) => put::<DoubleType>(w.typed(), v)?,
            Col::Bool(v) => put::<BoolType>(w.typed(), v)?,
        };
        w.close()?;
    }
    group.close()?;
    writer.close()?;
    Ok(rows)
}

/// One column's values, with definition levels only when it holds a null.
fn put<T: DataType>(w: &mut ColumnWriterImpl<'_, T>, v: &[Option<T::T>]) -> Result<usize> {
    let values: Vec<T::T> = v.iter().flatten().cloned().collect();
    let defined: Vec<i16> = v.iter().map(|x| i16::from(x.is_some())).collect();
    w.write_batch(&values, (values.len() < v.len()).then_some(&defined[..]), None)?;
    Ok(v.len())
}

/// Sends `request` (rebuilt per attempt); retries 429/5xx and transport errors, fails clearly otherwise.
fn send(url: &str, request: impl Fn() -> RequestBuilder) -> Result<Response> {
    let mut last = anyhow!("no attempt made");
    for attempt in 0..4u64 {
        std::thread::sleep(Duration::from_secs(attempt * attempt * 2));
        match request().send() {
            Ok(r) if r.status().is_success() => return Ok(r),
            Ok(r) if r.status().as_u16() == 429 || r.status().is_server_error() => last = anyhow!("{}", r.status()),
            Ok(r) => bail!("{url}: HTTP {} from the public source", r.status()),
            Err(e) => last = e.without_url().into(),
        }
    }
    Err(last.context(format!("{url}: request failed after 4 attempts")))
}

/// GET with the optional Socrata app token.
fn get(client: &Client, url: &str, query: &[(&str, String)]) -> Result<String> {
    let response = send(url, || {
        let request = client.get(url).query(query);
        match std::env::var(TOKEN_ENV) {
            Ok(token) => request.header("X-App-Token", token),
            Err(_) => request,
        }
    })?;
    response.text().with_context(|| format!("reading {url}"))
}

/// Every row of a SoQL query, paged with `$limit`/`$offset` over a stable `$order`.
fn fetch_rows(client: &Client, resource: &str, fields: &[&str], filter: &str, order: &str) -> Result<Vec<Vec<String>>> {
    let mut rows = Vec::new();
    for page in 0..MAX_PAGES {
        let query = [
            ("$select", fields.join(",")),
            ("$where", filter.to_owned()),
            ("$order", order.to_owned()),
            ("$limit", PAGE.to_string()),
            ("$offset", (page * PAGE).to_string()),
        ];
        let body = get(client, resource, &query)?;
        let mut reader = csv::Reader::from_reader(body.as_bytes());
        let header = reader.headers()?.clone();
        let at = fields
            .iter()
            .map(|f| header.iter().position(|h| h == *f).with_context(|| format!("{resource}: no field {f}")))
            .collect::<Result<Vec<_>>>()?;
        let before = rows.len();
        for record in reader.records() {
            let record = record?;
            rows.push(at.iter().map(|&i| record.get(i).unwrap_or("").to_owned()).collect());
        }
        if rows.len() - before < PAGE {
            return Ok(rows);
        }
    }
    bail!("{resource}: more than {MAX_PAGES} pages; narrow the query")
}

/// What the portal says about a dataset: (name, publisher, date its rows were last updated).
fn dataset_info(client: &Client, site: &str, id: &str) -> Result<(String, String, Option<String>)> {
    let meta: serde_json::Value = serde_json::from_str(&get(client, &format!("{site}/api/views/{id}.json"), &[])?)?;
    let text = |key: &str| meta[key].as_str().unwrap_or("").trim().to_owned();
    Ok((text("name"), text("attribution"), meta["rowsUpdatedAt"].as_i64().map(iso_date)))
}

fn sha256(path: &Path) -> Result<String> {
    Ok(format!("{:x}", Sha256::digest(fs::read(path)?)))
}

/// `YYYY-MM` that ends a coverage line such as `2019-01 to 2026-08 (monthly)`.
fn last_month(coverage: &str) -> Option<(i32, i32)> {
    let ym = coverage.split(" to ").nth(1)?.get(..7)?;
    Some((ym.get(..4)?.parse().ok()?, ym.get(5..)?.parse().ok()?))
}

/// `refresh [--check] [--out DIR] [--only TABLE[,TABLE]] [--months N]`; the data directory resolves as it
/// does for every other command. `--only` keeps every other table as committed; `--months` shortens the
/// On-Time and T-100 Segment windows (12 months) for testing.
pub fn run(args: &[String]) -> Result<()> {
    let data_dir = std::env::var_os("AIRPORT_DATA_DIR")
        .map_or_else(|| PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/../data")), PathBuf::from);
    let source = data_dir.join("snapshot");
    let (mut check, mut out, mut only, mut months) = (false, source.clone(), None::<Vec<String>>, 12);
    let mut it = args.iter();
    while let Some(arg) = it.next() {
        match arg.as_str() {
            "--check" => check = true,
            "--out" => out = PathBuf::from(it.next().context("--out needs a directory")?),
            "--only" => only = Some(it.next().context("--only needs tables")?.split(',').map(str::to_owned).collect()),
            "--months" => months = it.next().and_then(|n| n.parse().ok()).context("--months needs a number")?,
            other => bail!(
                "unknown refresh option `{other}`; use `refresh [--check] [--out DIR] [--only TABLE[,TABLE]] [--months N]`"
            ),
        }
    }
    let mut manifest: Manifest = serde_json::from_slice(&fs::read(source.join("manifest.json"))?)?;
    if let Some(t) = only.iter().flatten().find(|t| !manifest.tables.iter().any(|e| &e.table == *t)) {
        bail!("--only: no table `{t}` in the manifest");
    }
    let client = Client::builder()
        .user_agent(USER_AGENT)
        .cookie_store(true) // the TranStats download form keeps its session in a cookie
        .connect_timeout(Duration::from_secs(15))
        .timeout(Duration::from_secs(300))
        .build()?;
    let now = SystemTime::now().duration_since(UNIX_EPOCH)?.as_secs() as i64;
    let (y, m, d) = civil_from_days(now.div_euclid(86_400));
    if !check {
        fs::create_dir_all(&out)?; // --check writes nothing, not even the folder
    }
    let in_place = check || fs::canonicalize(&out)? == fs::canonicalize(&source)?;
    let cats_dir = data_dir.join("raw").join("cats");
    let mut staged = Vec::new();
    // API tables first: the T-100 Segment window ends at the airport-level T-100 table's latest month.
    let mut order: Vec<usize> = (0..manifest.tables.len()).collect();
    order.sort_by_key(|&i| manifest.tables[i].kind != "api");
    for i in order {
        let t100 = manifest.tables.iter().find(|t| t.table == "t100_airport_month");
        let t100_last = t100.and_then(|t| last_month(&t.coverage));
        let e = &mut manifest.tables[i];
        let wanted = only.as_ref().is_none_or(|o| o.contains(&e.table));
        if !wanted || (check && e.kind != "api") {
            if !in_place {
                fs::copy(source.join(&e.file), out.join(&e.file))?;
            }
            let why = if wanted { "file source with no update date to compare" } else { "not in --only" };
            println!("{}: kept as committed ({} rows; {why}: {})", e.table, e.rows, e.url);
            continue;
        }
        let (table, coverage, from) = if e.kind == "api" {
            let (site, id) = e.url.rsplit_once("/d/").with_context(|| format!("{}: not a Socrata URL", e.url))?;
            let info = dataset_info(&client, site, id);
            if check {
                let (_, _, updated) = info?;
                let (have, theirs) =
                    (e.updated.as_deref().unwrap_or("unknown"), updated.as_deref().unwrap_or("unknown"));
                let verdict =
                    if have < theirs { "snapshot is OLDER; run `airport refresh`" } else { "snapshot is current" };
                println!("{}: snapshot {have}, source {theirs} -> {verdict} ({site}/api/views/{id}.json)", e.table);
                continue;
            }
            let resource = format!("{site}/resource/{id}.csv");
            let (table, coverage) = match e.table.as_str() {
                "t100_airport_month" => {
                    let fields = T100.map(|(field, _)| field);
                    let filter = format!("reporting_month >= '{T100_FIRST_MONTH}T00:00:00'");
                    let order = "origin_airport_code,reporting_month";
                    t100_table(fetch_rows(&client, &resource, &fields, &filter, order)?)?
                }
                "airfare_market" => {
                    // The report lags by two to three quarters, so two calendar years always hold four.
                    let filter = format!("year >= {}", y - 2);
                    let order = "year,quarter,airport_1,airport_2";
                    airfare_table(fetch_rows(&client, &resource, &AIRFARE, &filter, order)?)?
                }
                other => bail!("no API loader for table {other}"),
            };
            // The portal's own name, publisher and update date; the manifest's values stand if it is silent.
            if let Ok((name, publisher, updated)) = info {
                e.title = if name.is_empty() { e.title.clone() } else { name };
                e.publisher = if publisher.is_empty() { e.publisher.clone() } else { publisher };
                e.updated = updated.or(e.updated.take());
            }
            (table, coverage, resource)
        } else {
            let today = (y as i32, m as i32, d as i32);
            let cx = files::Ctx { client: &client, today, months, t100_last, cats_dir: &cats_dir };
            let built = files::build(&e.table, &cx)?;
            e.updated = built.updated.or(e.updated.take());
            (built.table, built.coverage, e.url.clone())
        };
        let staging = out.join(format!("{}.staging", e.file));
        e.rows = write_parquet(&staging, &table)?;
        e.sha256 = sha256(&staging)?;
        e.coverage = coverage;
        let updated = e.updated.as_deref().unwrap_or("unknown");
        println!("{}: rebuilt from {from} ({} rows, {}, source updated {updated})", e.table, e.rows, e.coverage);
        staged.push((staging, out.join(&e.file)));
    }
    if check {
        return Ok(());
    }
    // Swap in only after every table was fetched and written, so a failure leaves the snapshot intact.
    for (staging, target) in staged {
        fs::rename(staging, target)?;
    }
    let secs = now.rem_euclid(86_400);
    manifest.built_at = format!("{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}+00:00", secs / 3600, secs / 60 % 60, secs % 60);
    fs::write(out.join("manifest.json"), serde_json::to_string_pretty(&manifest)? + "\n")?;
    println!("snapshot written to {} (built_at {})", out.display(), manifest.built_at);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{Snapshot, month_index};

    fn rows(lines: &[&str]) -> Vec<Vec<String>> {
        lines.iter().map(|l| l.split(',').map(str::to_owned).collect()).collect()
    }

    #[test]
    fn dates_round_trip() {
        assert_eq!(parse_date("2025-06-30T00:00:00.000").unwrap(), 20_269);
        assert_eq!(parse_date("1970-01-01").unwrap(), 0);
        assert_eq!(civil_from_days(19_782), (2024, 2, 29));
        assert_eq!(iso_date(1_795_046_400), "2026-11-19");
        assert!(parse_date("n/a").is_err());
    }

    #[test]
    fn socrata_rows_map_to_snapshot_columns() {
        let (t, coverage) = t100_table(rows(&[
            "BOS,2026-08-01T00:00:00.000,10,900,1000,850.5,7,8,700,800,600.0,2,200,200,",
            ",2026-08-01T00:00:00.000,1,1,1,1,1,1,1,1,1,1,1,1,1",
            "ANC,2019-01-01T00:00:00.000,5,,50,300,9,5,40,50,300,,,,",
        ]))
        .unwrap();
        assert_eq!(coverage, "2019-01 to 2026-08 (monthly)");
        assert_eq!(t[0], ("airport", Col::Text(vec![Some("ANC".into()), Some("BOS".into())])));
        assert_eq!(t[1], ("month", Col::Date(vec![Some(17_897), Some(20_666)])));
        assert_eq!(t[3], ("passengers", Col::Long(vec![Some(0), Some(900)])));
        assert_eq!(t[14], ("intl_avg_distance_mi", Col::Real(vec![None, None])));

        let (a, coverage) = airfare_table(rows(&[
            "2024,4,AAA,BBB,1,1,1",
            "2026,1,BOS,LAX,2611,900.5,310.25",
            "2025,4,BOS,LAX,2611,800,300",
            "2025,3,BOS,LAX,2611,800,300",
            "2025,2,BOS,LAX,2611,800,300",
            "2026,1,ATL,MCO,404,,120",
        ]))
        .unwrap();
        assert_eq!(coverage, "2025-Q2 to 2026-Q1 (quarterly, domestic)");
        assert_eq!(a[0], ("year", Col::Int([2025, 2025, 2025, 2026, 2026].map(Some).to_vec())));
        assert_eq!(a[2].1, Col::Text(["BOS", "BOS", "BOS", "ATL", "BOS"].map(|s| Some(s.into())).to_vec()));
        assert_eq!(a[5].1, Col::Real(vec![Some(800.0), Some(800.0), Some(800.0), None, Some(900.5)]));
    }

    #[test]
    fn written_parquet_loads_through_the_snapshot_loader() {
        let dir = std::env::temp_dir().join(format!("v3-refresh-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let (t100, _) = t100_table(rows(&[
            "BOS,2026-08-01T00:00:00.000,10,900,1000,850.5,7,8,700,800,600.0,2,200,200,",
            "ANC,2019-01-01T00:00:00.000,5,40,50,300,9,5,40,50,300,0,0,0,0",
        ]))
        .unwrap();
        let (fares, _) = airfare_table(rows(&["2026,1,BOS,LAX,2611,900.5,310.25"])).unwrap();
        let mut tables = Vec::new();
        for (name, table) in [("t100_airport_month", t100), ("airfare_market", fares)] {
            let path = dir.join(format!("{name}.parquet"));
            let rows = write_parquet(&path, &table).unwrap();
            let (file, sha256, blank) = (format!("{name}.parquet"), sha256(&path).unwrap(), String::new);
            let (title, url, coverage, publisher) = (blank(), blank(), blank(), blank());
            let (table, kind, updated, supplementary) = (name.into(), "api".into(), None, None);
            tables.push(Entry {
                table,
                title,
                url,
                kind,
                coverage,
                publisher,
                updated,
                supplementary,
                file,
                rows,
                sha256,
            });
        }
        let manifest = Manifest { built_at: String::new(), tables };
        fs::write(dir.join("manifest.json"), serde_json::to_string_pretty(&manifest).unwrap()).unwrap();
        let s = Snapshot::load(&dir).unwrap();
        fs::remove_dir_all(&dir).unwrap();
        let bos = &s.t100[1];
        assert_eq!((s.t100.len(), s.t100[0].airport.as_str(), s.t100[0].month), (2, "ANC", month_index(2019, 1)));
        assert_eq!((bos.month, bos.departures, bos.passengers, bos.seats), (month_index(2026, 8), 10, 900, 1000));
        assert_eq!((bos.avg_distance_mi, bos.intl_departures, bos.intl_avg_distance_mi), (Some(850.5), 2, None));
        let f = &s.airfare[0];
        assert_eq!((f.year, f.quarter, f.airport_1.as_str(), f.airport_2.as_str()), (2026, 1, "BOS", "LAX"));
        assert_eq!((f.distance_mi, f.passengers_per_day, f.avg_fare_usd), (2611.0, 900.5, 310.25));
    }

    #[test]
    fn manifest_round_trips_byte_for_byte() {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../data/snapshot/manifest.json");
        let text = fs::read_to_string(path).unwrap().replace("\r\n", "\n");
        let manifest: Manifest = serde_json::from_str(&text).unwrap();
        assert_eq!(serde_json::to_string_pretty(&manifest).unwrap() + "\n", text);
    }
}
