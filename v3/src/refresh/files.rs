//! The snapshot's file tables, rebuilt from public downloads: BTS TranStats (On-Time, T-100 Segment),
//! the FAA enplanement workbook, OurAirports, and the CATS Form 127 exports committed under data/raw/cats
//! (CATS offers no download URL; its exports are saved by hand from https://cats.airports.faa.gov/reports).
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::fs;
use std::io::{Cursor, Read};
use std::path::Path;

use anyhow::{Context, Result, bail};
use calamine::{Data, Reader, Xlsx, open_workbook_from_rs};
use reqwest::blocking::Client;

use super::{Col, Table, days_from_civil, iso_date, real, send};

pub struct Built {
    pub table: Table,
    pub coverage: String,
    pub updated: Option<String>,
}

pub struct Ctx<'a> {
    pub client: &'a Client,
    /// Today as (year, month, day).
    pub today: (i32, i32, i32),
    /// Months of On-Time and T-100 Segment data to fetch (12; fewer only for testing).
    pub months: usize,
    /// Latest month of the airport-level T-100 table: the segment table's window ends there.
    pub t100_last: Option<(i32, i32)>,
    pub cats_dir: &'a Path,
}

pub fn build(table: &str, cx: &Ctx) -> Result<Built> {
    match table {
        "ontime_route_month" => ontime(cx),
        "t100_segment_month" => t100_segment(cx),
        "faa_boardings" => boardings(cx),
        "cats_financials" => cats(cx.cats_dir),
        "airports" => airports(cx),
        "runways" => runways(cx),
        other => bail!("no file loader for table {other}"),
    }
}

type Month = (i32, i32);
fn previous((y, m): Month) -> Month {
    if m == 1 { (y - 1, 12) } else { (y, m - 1) }
}
/// The `n` months ending at `last`, oldest first.
fn window(last: Month, n: usize) -> Vec<Month> {
    let mut months: Vec<Month> = std::iter::successors(Some(last), |&m| Some(previous(m))).take(n).collect();
    months.reverse();
    months
}
fn day(month: Month) -> i32 {
    days_from_civil(month.0, month.1, 1)
}

/// One column from row structs; `wrap` is the `Col` variant.
fn col<R, T>(rows: &[R], wrap: fn(Vec<Option<T>>) -> Col, f: impl Fn(&R) -> Option<T>) -> Col {
    wrap(rows.iter().map(f).collect())
}
fn add(sum: &mut Option<f64>, value: Option<f64>) {
    if let Some(v) = value {
        *sum = Some(sum.unwrap_or(0.0) + v);
    }
}

fn download(client: &Client, url: &str) -> Result<Vec<u8>> {
    Ok(send(url, || client.get(url))?.bytes().with_context(|| format!("reading {url}"))?.to_vec())
}
fn exists(client: &Client, url: &str) -> bool {
    client.head(url).send().is_ok_and(|r| r.status().is_success())
}
/// The day a file last changed, from its Last-Modified header (`Mon, 28 Sep 2026 12:00:00 GMT`).
fn last_modified(client: &Client, url: &str) -> Option<String> {
    let response = client.head(url).send().ok().filter(|r| r.status().is_success())?;
    http_date(response.headers().get("last-modified")?.to_str().ok()?)
}
fn http_date(stamp: &str) -> Option<String> {
    let p: Vec<&str> = stamp.split_whitespace().collect();
    const MONTHS: [&str; 12] = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    let m = MONTHS.iter().position(|x| Some(x) == p.get(2))? + 1;
    Some(format!("{}-{m:02}-{:02}", p.get(3)?, p.get(1)?.parse::<u32>().ok()?))
}

/// Positions of `names` in a CSV header (case-insensitive, as the sources vary).
fn columns<R: Read>(reader: &mut csv::Reader<R>, names: &[&str]) -> Result<Vec<usize>> {
    let header = reader.headers()?.clone();
    let at = |n: &&str| header.iter().position(|h| h.trim().eq_ignore_ascii_case(n));
    names.iter().map(|n| at(n).with_context(|| format!("CSV has no column {n}"))).collect()
}
/// Every record's `at` fields.
fn records<R: Read>(mut reader: csv::Reader<R>, at: &[usize]) -> Result<Vec<Vec<String>>> {
    let pick = |r: csv::StringRecord| at.iter().map(|&i| r.get(i).unwrap_or("").to_owned()).collect();
    reader.records().map(|r| Ok(pick(r?))).collect()
}
/// Runs `f` over the first CSV inside a zip, streaming it.
fn zipped_csv<T>(bytes: &[u8], f: impl FnOnce(csv::Reader<&mut dyn Read>) -> Result<T>) -> Result<T> {
    let mut archive = zip::ZipArchive::new(Cursor::new(bytes))?;
    let names = archive.file_names().collect::<Result<Vec<_>, _>>()?;
    let name = names.iter().find(|n| n.to_lowercase().ends_with(".csv")).context("no CSV in the zip")?.to_string();
    let mut file = archive.by_name(&name)?;
    f(csv::ReaderBuilder::new().flexible(true).from_reader(&mut file as &mut dyn Read))
}

#[derive(Default)]
struct Route {
    flights: i64,
    cancelled: Option<f64>,
    distance: (f64, i64),
    taxi_out: (Option<f64>, i64),
    dep_delay: (Option<f64>, i64),
    delayed_15: Option<f64>,
}
const ONTIME_FIELDS: [&str; 7] = ["Origin", "Dest", "Cancelled", "Distance", "TaxiOut", "DepDelayMinutes", "DepDel15"];

/// One route's flights of a month, summed so later averages (per airport, per quarter) stay exact.
fn add_flight(routes: &mut BTreeMap<(String, String), Route>, f: &[&str]) {
    let r = routes.entry((f[0].to_owned(), f[1].to_owned())).or_default();
    r.flights += 1;
    add(&mut r.cancelled, real(f[2]));
    if let Some(d) = real(f[3]) {
        r.distance = (r.distance.0 + d, r.distance.1 + 1);
    }
    for (acc, v) in [(&mut r.taxi_out, real(f[4])), (&mut r.dep_delay, real(f[5]))] {
        add(&mut acc.0, v);
        acc.1 += i64::from(v.is_some());
    }
    add(&mut r.delayed_15, real(f[6]));
}

/// BTS On-Time: the newest published months, one row per route and month (domestic, reporting carriers).
fn ontime(cx: &Ctx) -> Result<Built> {
    let url = |(y, m): Month| {
        format!(
            "https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_{y}_{m}.zip"
        )
    };
    let mut last = (cx.today.0, cx.today.1);
    // The newest month is published with a lag of a few months.
    if !(0..8).any(|_| {
        last = previous(last);
        exists(cx.client, &url(last))
    }) {
        bail!("no On-Time file published in the 8 months before {}-{:02}", cx.today.0, cx.today.1);
    }
    let months = window(last, cx.months);
    let mut rows = Vec::new();
    for &month in &months {
        let routes = zipped_csv(&download(cx.client, &url(month))?, |mut reader| {
            let at = columns(&mut reader, &ONTIME_FIELDS)?;
            let mut routes = BTreeMap::new();
            for record in reader.records() {
                let record = record?;
                add_flight(&mut routes, &at.iter().map(|&i| record.get(i).unwrap_or("")).collect::<Vec<_>>());
            }
            Ok(routes)
        })?;
        rows.extend(routes.into_iter().map(|((origin, dest), r)| (origin, dest, day(month), r)));
    }
    let whole = |v: Option<f64>| v.map(|x| x.round() as i64);
    let table = vec![
        ("origin", col(&rows, Col::Text, |r| Some(r.0.clone()))),
        ("dest", col(&rows, Col::Text, |r| Some(r.1.clone()))),
        ("month", col(&rows, Col::Date, |r| Some(r.2))),
        ("flights", col(&rows, Col::Long, |r| Some(r.3.flights))),
        ("cancelled", col(&rows, Col::Long, |r| whole(r.3.cancelled))),
        (
            "distance_mi",
            col(&rows, Col::Real, |r| (r.3.distance.1 > 0).then(|| r.3.distance.0 / r.3.distance.1 as f64)),
        ),
        ("taxi_out_min_sum", col(&rows, Col::Real, |r| r.3.taxi_out.0)),
        ("taxi_out_n", col(&rows, Col::Long, |r| Some(r.3.taxi_out.1))),
        ("dep_delay_min_sum", col(&rows, Col::Real, |r| r.3.dep_delay.0)),
        ("dep_delay_n", col(&rows, Col::Long, |r| Some(r.3.dep_delay.1))),
        ("dep_delayed_15", col(&rows, Col::Long, |r| whole(r.3.delayed_15))),
    ];
    let ((y0, m0), (y1, m1)) = (months[0], last);
    let coverage =
        format!("{y0}-{m0:02} to {y1}-{m1:02} (monthly, domestic, reporting carriers; summed per route and month)");
    Ok(Built { table, coverage, updated: last_modified(cx.client, &url(last)) })
}

const T100_FORM: &str = "https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ=FMG&QO_fu146_anzr=Nv4%20Pn44vr45";
/// A record's key (carrier, entity, route, aircraft, class, data source, month), then its values.
const T100_FIELDS: [&str; 13] = [
    "UNIQUE_CARRIER",
    "UNIQUE_CARRIER_ENTITY",
    "ORIGIN",
    "DEST",
    "AIRCRAFT_TYPE",
    "AIRCRAFT_CONFIG",
    "CLASS",
    "DATA_SOURCE",
    "YEAR",
    "MONTH",
    "ORIGIN_COUNTRY",
    "DISTANCE",
    "DEPARTURES_PERFORMED",
];
const T100_KEY: usize = 10;

/// An HTML attribute's raw value within one tag.
fn attr<'a>(tag: &'a str, key: &str) -> Option<&'a str> {
    let tag = &tag[..tag.find('>').unwrap_or(tag.len())];
    let start = tag.find(&format!(" {key}=\""))? + key.len() + 3;
    Some(&tag[start..start + tag[start..].find('"')?])
}

/// Adds one month's records; exact repeats are dropped, one key with different values is an error.
fn add_records(seen: &mut HashMap<Vec<String>, Vec<String>>, rows: Vec<Vec<String>>) -> Result<()> {
    for row in rows {
        match seen.get(&row[..T100_KEY]) {
            Some(prev) if *prev != row => bail!("T-100 segment records conflict: {:?}", &row[..T100_KEY]),
            Some(_) => {}
            None => _ = seen.insert(row[..T100_KEY].to_vec(), row),
        }
    }
    Ok(())
}

/// Departures performed per route, month, service class and domestic flag, from US airports only.
fn segment_table(records: impl IntoIterator<Item = Vec<String>>) -> Result<Table> {
    let mut groups: BTreeMap<_, Option<f64>> = BTreeMap::new();
    for r in records.into_iter().filter(|r| r[10] == "US") {
        // Missing, or zero between two different airports: unknown, not zero miles.
        let distance = real(&r[11]).filter(|d| *d > 0.0 || r[2] == r[3]);
        let month = (r[8].trim().parse().context("T-100: bad YEAR")?, r[9].trim().parse().context("T-100: bad MONTH")?);
        let key =
            (r[2].clone(), r[3].clone(), day(month), r[6].clone(), r[7].starts_with('D'), distance.map(f64::to_bits));
        add(groups.entry(key).or_default(), real(&r[12]));
    }
    let rows: Vec<_> = groups.into_iter().filter(|(_, d)| d.is_some_and(|d| d > 0.0)).collect();
    Ok(vec![
        ("origin", col(&rows, Col::Text, |(k, _)| Some(k.0.clone()))),
        ("dest", col(&rows, Col::Text, |(k, _)| Some(k.1.clone()))),
        ("month", col(&rows, Col::Date, |(k, _)| Some(k.2))),
        ("distance_mi", col(&rows, Col::Real, |(k, _)| k.5.map(f64::from_bits))),
        ("domestic", col(&rows, Col::Bool, |(k, _)| Some(k.4))),
        ("service_class", col(&rows, Col::Text, |(k, _)| Some(k.3.clone()))),
        ("departures", col(&rows, Col::Long, |(_, d)| d.map(|d| d.round() as i64))),
    ])
}

/// BTS T-100 Segment (all carriers) from the TranStats download form; it has no API.
fn t100_segment(cx: &Ctx) -> Result<Built> {
    let last = cx.t100_last.context("t100_segment_month: the T-100 airport table has no latest month")?;
    let page = send(T100_FORM, || cx.client.get(T100_FORM))?.text()?;
    let state: Vec<(String, String)> = (page.split("<input").skip(1))
        .filter_map(|tag| Some((attr(tag, "name")?, attr(tag, "value").unwrap_or(""))))
        .filter(|(name, _)| name.starts_with("__"))
        .map(|(n, v)| (n.to_owned(), v.to_owned()))
        .collect();
    let mut seen = HashMap::new();
    for (y, m) in window(last, cx.months) {
        let mut form = state.clone();
        for (k, v) in [("cboGeography", "All"), ("cboYear", &y.to_string()), ("cboPeriod", &m.to_string())] {
            form.push((k.to_owned(), v.to_owned()));
        }
        form.push(("btnDownload".into(), "Download".into()));
        form.extend(T100_FIELDS.map(|f| (f.to_owned(), "on".to_owned())));
        let bytes = send(T100_FORM, || cx.client.post(T100_FORM).form(&form))?.bytes()?;
        if !bytes.starts_with(b"PK") {
            bail!("TranStats returned no zip for {y}-{m:02}");
        }
        let rows = zipped_csv(&bytes, |mut reader| {
            let at = columns(&mut reader, &T100_FIELDS)?;
            records(reader, &at)
        })?;
        add_records(&mut seen, rows)?;
    }
    let table = segment_table(seen.into_values())?;
    let Some((_, Col::Date(months))) = table.get(2) else { bail!("t100_segment_month: no month column") };
    let months: BTreeSet<i32> = months.iter().flatten().copied().collect();
    let ym = |d: Option<&i32>| d.map_or(String::new(), |&d| iso_date(i64::from(d) * 86_400)[..7].to_owned());
    let coverage = format!(
        "{} to {} ({} of 12 months; departures performed from US airports, all carriers, by route, service class and domestic/international)",
        ym(months.first()),
        ym(months.last()),
        months.len()
    );
    let (y, m, d) = cx.today;
    let today = format!("{y:04}-{m:02}-{d:02}"); // the access date: TranStats gives none
    Ok(Built { table, coverage, updated: Some(today) })
}

const BOARDINGS: &str = "https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger/arp-cyYEAR-commercial-service-enplanements.xlsx";

/// FAA calendar-year enplanements (published in the second half of the following year) and hub class.
fn boardings(cx: &Ctx) -> Result<Built> {
    let (year, url, bytes) = [cx.today.0 - 1, cx.today.0 - 2]
        .into_iter()
        .find_map(|y| {
            let url = BOARDINGS.replace("YEAR", &y.to_string());
            download(cx.client, &url).ok().map(|b| (y, url, b))
        })
        .with_context(|| format!("no FAA enplanement workbook for {} or {}", cx.today.0 - 1, cx.today.0 - 2))?;
    let mut book: Xlsx<_> = open_workbook_from_rs(Cursor::new(bytes))?;
    let sheet = book.worksheet_range_at(0).context("FAA workbook has no sheet")??;
    let rows: Vec<&[Data]> = sheet.rows().collect();
    Ok(Built {
        table: boardings_table(year, &rows)?,
        coverage: format!("CY{year} (annual, commercial service airports)"),
        updated: last_modified(cx.client, &url),
    })
}

fn boardings_table(year: i32, rows: &[&[Data]]) -> Result<Table> {
    let header: Vec<String> = rows.first().context("FAA workbook is empty")?.iter().map(|c| c.to_string()).collect();
    let find = |f: &dyn Fn(&str) -> bool, what: &str| {
        header.iter().position(|h| f(h.trim())).with_context(|| format!("FAA workbook has no column {what}"))
    };
    let named = |name: &str| find(&|h| h == name, name);
    let cy = |y: i32| format!("CY {:02}", y % 100);
    let (locid, state, name, hub) = (named("Locid")?, named("ST")?, named("Airport Name")?, named("Hub")?);
    let (current, prior) =
        (find(&|h| h.starts_with(&cy(year)), &cy(year))?, find(&|h| h.starts_with(&cy(year - 1)), "prior CY")?);
    let text = |r: &[Data], i: usize| r.get(i).map_or(String::new(), |c| c.to_string().trim().to_owned());
    let count = |r: &[Data], i: usize| match r.get(i) {
        Some(Data::Int(v)) => Some(*v),
        Some(Data::Float(v)) => Some(v.trunc() as i64),
        _ => None,
    };
    let rows: Vec<_> = rows[1..].iter().filter(|r| !text(r, locid).is_empty() && count(r, current).is_some()).collect();
    let hub_class = |r: &[Data]| match text(r, hub).as_str() {
        "L" => "large",
        "M" => "medium",
        "S" => "small",
        "N" => "nonhub",
        _ => "other",
    };
    Ok(vec![
        ("airport", col(&rows, Col::Text, |r| Some(text(r, locid)))),
        ("state", col(&rows, Col::Text, |r| Some(text(r, state)))),
        ("name", col(&rows, Col::Text, |r| Some(text(r, name)))),
        ("hub_class", col(&rows, Col::Text, |r| Some(hub_class(r).to_owned()))),
        ("enplanements", col(&rows, Col::Long, |r| count(r, current))),
        ("enplanements_prior_year", col(&rows, Col::Long, |r| count(r, prior))),
    ])
}

/// CATS money cell: "$1,234" -> 1234, "($5)" -> -5, "-" or "" -> none.
fn amount(s: &str) -> Result<Option<f64>> {
    let s = s.trim();
    if s.is_empty() || s == "-" {
        return Ok(None);
    }
    let digits: String = s.chars().filter(|c| !"$,()".contains(*c) && !c.is_whitespace()).collect();
    let v: f64 = digits.parse().with_context(|| format!("CATS: not an amount: {s:?}"))?;
    Ok(Some(if s.starts_with('(') && s.ends_with(')') { -v } else { v }))
}
/// "06/30/2025" -> days; a filing that gives only the year as its FYE has no date.
fn us_date(s: &str) -> Result<Option<i32>> {
    let s = s.trim();
    if s.is_empty() || (s.len() == 4 && s.bytes().all(|b| b.is_ascii_digit())) {
        return Ok(None);
    }
    let p: Vec<i32> =
        s.split('/').map(str::parse).collect::<Result<_, _>>().with_context(|| format!("CATS: bad date {s:?}"))?;
    match p[..] {
        [m, d, y] => Ok(Some(days_from_civil(y, m, d))),
        _ => bail!("CATS: bad date {s:?}"),
    }
}

const CATS_MONEY: [(&str, &str); 6] = [
    ("operating_revenue_usd", "Total Operating Revenue"),
    ("aeronautical_revenue_usd", "Total Aeronautical Revenue"),
    ("non_aeronautical_revenue_usd", "Total Non-Aeronautical Revenue"),
    ("passenger_airline_revenue_usd", "Total Passenger Airline Aeronautical Revenue"),
    ("operating_expenses_usd", "Total Operating Expenses"),
    // Before depreciation: the cash operating cost, the basis for a payback on new capex.
    ("operating_expenses_before_depreciation_usd", "Subtotal - Operating Expenses"),
];
const CATS_TEXT: [&str; 7] = ["Location ID", "Airport name", "State", "Hub size", "Year", "FYE", "Date filed"];
const CATS_TAIL: [&str; 2] = ["Enplanements", "Passenger Airline CPE (line 1.6 / 16.1)"];

/// Rows of one CATS Form 127 export: a title, an "As of" line and a blank line precede the header.
fn cats_rows(text: &str) -> Result<Vec<Vec<String>>> {
    let start =
        if text.starts_with("\"Year\",") { 0 } else { text.find("\n\"Year\",").context("CATS: no header")? + 1 };
    let mut reader = csv::Reader::from_reader(&text.as_bytes()[start..]);
    let names: Vec<&str> =
        CATS_TEXT.iter().chain(CATS_MONEY.iter().map(|(_, h)| h)).chain(&CATS_TAIL).copied().collect();
    let at = columns(&mut reader, &names)?;
    records(reader, &at)
}

/// CATS Form 127 operating and financial summaries, keyed by FAA location id and fiscal year.
fn cats(dir: &Path) -> Result<Built> {
    let mut files: Vec<_> = fs::read_dir(dir)
        .with_context(|| format!("reading {}", dir.display()))?
        .filter_map(|e| e.ok()?.file_name().into_string().ok())
        .filter(|n| n.starts_with("form127_fy") && n.ends_with(".csv") && n[10..].contains('_'))
        .collect();
    files.sort();
    let mut rows = Vec::new();
    let mut seen = HashSet::new();
    for file in &files {
        for r in cats_rows(&fs::read_to_string(dir.join(file))?)? {
            let airport = r[0].trim().to_uppercase();
            let year: i32 = r[4].trim().parse().context("CATS: bad Year")?;
            if !seen.insert((airport.clone(), year)) {
                bail!("{file}: {airport} FY{year} appears in two exports");
            }
            let money: Vec<Option<i64>> =
                r[7..13].iter().map(|s| Ok(amount(s)?.map(|v| v.round_ties_even() as i64))).collect::<Result<_>>()?;
            let enplanements = amount(&r[13])?.map(|v| v.round_ties_even() as i64);
            let per = money[0].zip(enplanements.filter(|e| *e != 0)).map(|(rev, e)| rev as f64 / e as f64);
            let per = per.map(|x| format!("{x:.2}").parse::<f64>()).transpose()?;
            let texts = r[1..4].iter().map(|s| s.trim().to_owned()).collect::<Vec<_>>();
            rows.push((
                airport,
                texts,
                year,
                us_date(&r[5])?,
                us_date(&r[6])?,
                money,
                enplanements,
                per,
                amount(&r[14])?,
            ));
        }
    }
    let mut table = vec![
        ("airport", col(&rows, Col::Text, |r| Some(r.0.clone()))),
        ("name", col(&rows, Col::Text, |r| Some(r.1[0].clone()))),
        ("state", col(&rows, Col::Text, |r| Some(r.1[1].clone()))),
        ("hub_size", col(&rows, Col::Text, |r| Some(r.1[2].clone()))),
        ("fiscal_year", col(&rows, Col::Int, |r| Some(r.2))),
        ("fiscal_year_end", col(&rows, Col::Date, |r| r.3)),
        ("date_filed", col(&rows, Col::Date, |r| r.4)),
    ];
    for (i, (name, _)) in CATS_MONEY.iter().enumerate() {
        table.push((name, col(&rows, Col::Long, |r| r.5[i])));
    }
    table.push(("enplanements", col(&rows, Col::Long, |r| r.6)));
    table.push(("revenue_per_enplanement", col(&rows, Col::Real, |r| r.7)));
    table.push(("airline_cost_per_enplanement", col(&rows, Col::Real, |r| r.8)));
    let years: BTreeSet<i32> = rows.iter().map(|r| r.2).collect();
    let (first, last) = (years.first().context("CATS: no filings")?, years.last().unwrap_or(&0));
    let span = if first == last { format!("FY{first}") } else { format!("FY{first} to FY{last}") };
    Ok(Built {
        coverage: format!("{span} (annual, sponsor fiscal years; {} airport filings)", rows.len()),
        updated: rows.iter().filter_map(|r| r.4).max().map(|d| iso_date(i64::from(d) * 86_400)),
        table,
    })
}

const OURAIRPORTS: &str = "https://davidmegginson.github.io/ourairports-data/";
const HARD_SURFACES: [&str; 8] = ["ASP", "CON", "PEM", "BIT", "ASPH", "CONC", "ASPHALT", "CONCRETE"];
const AIRPORT_FIELDS: [&str; 10] = [
    "iata_code",
    "ident",
    "name",
    "municipality",
    "iso_region",
    "type",
    "scheduled_service",
    "latitude_deg",
    "longitude_deg",
    "iso_country",
];

/// Rows of a CSV (named fields only) plus the file's Last-Modified day.
fn csv_rows(cx: &Ctx, url: &str, fields: &[&str]) -> Result<(Vec<Vec<String>>, Option<String>)> {
    let bytes = download(cx.client, url)?;
    let mut reader = csv::Reader::from_reader(&bytes[..]);
    let at = columns(&mut reader, fields)?;
    Ok((records(reader, &at)?, last_modified(cx.client, url)))
}

/// OurAirports airports in AIRPORT_FIELDS order: US, with an IATA code, not closed; sorted by IATA code.
fn us_airports(rows: Vec<Vec<String>>) -> Vec<Vec<String>> {
    let mut rows: Vec<_> = rows.into_iter().filter(|r| r[9] == "US" && !r[0].is_empty() && r[5] != "closed").collect();
    rows.sort_by(|a, b| a[0].cmp(&b[0]));
    rows
}

fn airports(cx: &Ctx) -> Result<Built> {
    let (rows, updated) = csv_rows(cx, &format!("{OURAIRPORTS}airports.csv"), &AIRPORT_FIELDS)?;
    let rows = us_airports(rows);
    let num = |s: &str| s.trim().parse::<f64>().with_context(|| format!("OurAirports: bad coordinate {s:?}"));
    let coords = rows.iter().map(|r| Ok((num(&r[7])?, num(&r[8])?))).collect::<Result<Vec<_>>>()?;
    let text = |i: usize| col(&rows, Col::Text, |r| Some(r[i].clone()));
    let table = vec![
        ("airport", text(0)),
        ("icao", text(1)),
        ("name", text(2)),
        ("city", text(3)),
        ("state", col(&rows, Col::Text, |r| Some(r[4].chars().skip(3).collect()))),
        ("type", text(5)),
        ("scheduled_service", col(&rows, Col::Bool, |r| Some(r[6] == "yes"))),
        ("latitude", Col::Real(coords.iter().map(|c| Some(c.0)).collect())),
        ("longitude", Col::Real(coords.iter().map(|c| Some(c.1)).collect())),
    ];
    Ok(Built { table, coverage: "current (US airports with an IATA code)".into(), updated })
}

fn runways(cx: &Ctx) -> Result<Built> {
    let (airports, _) = csv_rows(cx, &format!("{OURAIRPORTS}airports.csv"), &AIRPORT_FIELDS)?;
    let fields = ["airport_ident", "le_ident", "he_ident", "length_ft", "surface", "closed"];
    let (rows, updated) = csv_rows(cx, &format!("{OURAIRPORTS}runways.csv"), &fields)?;
    Ok(Built {
        table: runways_table(&us_airports(airports), rows),
        coverage: "current (open runways only)".into(),
        updated,
    })
}

/// Open runways of the given airports, sorted by airport and runway (unnamed last). An empty
/// runway end or surface is unknown, so the runway name, surface and hard-surface flag are null.
fn runways_table(airports: &[Vec<String>], rows: Vec<Vec<String>>) -> Table {
    let iata: HashMap<&str, &str> = airports.iter().map(|a| (a[1].as_str(), a[0].as_str())).collect();
    let mut rows: Vec<_> = (rows.into_iter())
        .filter(|r| r[5].is_empty() || r[5] == "0")
        .filter_map(|r| {
            let name = (!r[1].is_empty() && !r[2].is_empty()).then(|| format!("{}/{}", r[1], r[2]));
            let surface = (!r[4].is_empty()).then(|| r[4].to_uppercase());
            Some((iata.get(r[0].as_str())?.to_string(), name, r[3].trim().parse::<i32>().ok(), surface))
        })
        .collect();
    rows.sort_by(|a, b| (&a.0, a.1.is_none(), &a.1).cmp(&(&b.0, b.1.is_none(), &b.1)));
    vec![
        ("airport", col(&rows, Col::Text, |r| Some(r.0.clone()))),
        ("runway", col(&rows, Col::Text, |r| r.1.clone())),
        ("length_ft", col(&rows, Col::Int, |r| r.2)),
        ("surface", col(&rows, Col::Text, |r| r.3.clone())),
        ("hard_surface", col(&rows, Col::Bool, |r| r.3.as_ref().map(|s| HARD_SURFACES.contains(&s.as_str())))),
    ]
}

#[cfg(test)]
mod tests {
    use std::io::Write;

    use super::*;

    fn strings(lines: &[&str]) -> Vec<Vec<String>> {
        lines.iter().map(|l| l.split(',').map(str::to_owned).collect()).collect()
    }

    #[test]
    fn months_dates_and_form_fields() {
        assert_eq!(window((2026, 2), 3), vec![(2025, 12), (2026, 1), (2026, 2)]);
        assert_eq!(http_date("Mon, 28 Sep 2026 12:00:00 GMT").as_deref(), Some("2026-09-28"));
        assert_eq!(http_date("garbage"), None);
        let tag = r#" type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="abc=" />"#;
        assert_eq!(
            (attr(tag, "name"), attr(tag, "value"), attr(tag, "src")),
            (Some("__VIEWSTATE"), Some("abc="), None)
        );
    }

    #[test]
    fn ontime_csv_in_a_zip_sums_per_route() {
        let mut zip = zip::ZipWriter::new(Cursor::new(Vec::new()));
        zip.start_file("month.csv", zip::write::SimpleFileOptions::default()).unwrap();
        let csv = "Year,Month,Origin,Dest,Cancelled,Distance,TaxiOut,DepDelayMinutes,DepDel15\n\
                   2026,9,BOS,LAX,0.00,2611.00,10.00,5.00,0.00\n2026,9,BOS,LAX,1.00,2611.00,,,\n\
                   2026,9,ATL,MCO,0.00,404.00,20.00,30.00,1.00\n";
        zip.write_all(csv.as_bytes()).unwrap();
        let bytes = zip.finish().unwrap().into_inner();
        let routes = zipped_csv(&bytes, |mut reader| {
            let at = columns(&mut reader, &ONTIME_FIELDS)?;
            let mut routes = BTreeMap::new();
            for r in records(reader, &at)? {
                add_flight(&mut routes, &r.iter().map(String::as_str).collect::<Vec<_>>());
            }
            Ok(routes)
        })
        .unwrap();
        let bos = &routes[&("BOS".to_owned(), "LAX".to_owned())];
        assert_eq!(
            (bos.flights, bos.cancelled, bos.distance, bos.taxi_out),
            (2, Some(1.0), (5222.0, 2), (Some(10.0), 1))
        );
        assert_eq!((bos.dep_delay, bos.delayed_15), ((Some(5.0), 1), Some(0.0)));
        assert_eq!(routes.keys().next().unwrap().0, "ATL");
    }

    #[test]
    fn t100_segments_dedupe_filter_and_group() {
        let mut seen = HashMap::new();
        let rows = strings(&[
            "AA,1,BOS,LAX,1,1,F,DU,2026,8,US,2611,10",
            "AA,1,BOS,LAX,1,1,F,DU,2026,8,US,2611,10", // exact repeat: dropped
            "UA,1,BOS,LAX,2,1,F,DU,2026,8,US,2611,5",
            "BA,1,BOS,LHR,1,1,F,IF,2026,8,US,3255,7",
            "BA,1,LHR,BOS,1,1,F,IF,2026,8,GB,3255,7", // not from a US airport
            "XX,1,BOS,ORH,1,1,L,DU,2026,8,US,0,3",    // zero miles between two airports: unknown
            "YY,1,BOS,PVD,1,1,F,DU,2026,8,US,50,0",   // no departures: dropped
        ]);
        add_records(&mut seen, rows).unwrap();
        let t = segment_table(seen.clone().into_values()).unwrap();
        assert_eq!(t[1].1, Col::Text(["LAX", "LHR", "ORH"].map(|s| Some(s.into())).to_vec()));
        assert_eq!(t[3].1, Col::Real(vec![Some(2611.0), Some(3255.0), None]));
        assert_eq!(t[4].1, Col::Bool(vec![Some(true), Some(false), Some(true)]));
        assert_eq!(t[6].1, Col::Long(vec![Some(15), Some(7), Some(3)]));
        let conflict = strings(&["AA,1,BOS,LAX,1,1,F,DU,2026,8,US,2611,11"]);
        assert!(add_records(&mut seen, conflict).is_err());
    }

    #[test]
    fn boardings_rows_map_to_columns() {
        let s = |v: &str| Data::String(v.into());
        let rows = [
            vec![s("Locid"), s("ST"), s("Airport Name"), s("Hub"), s("CY 25 Enplanements"), s("CY 24 Enplanements")],
            vec![
                s("BOS"),
                s("MA"),
                s(" General Edward Lawrence Logan Intl "),
                s("L"),
                Data::Float(2.0e7),
                Data::Int(19),
            ],
            vec![s("XYZ"), s("AK"), s("Tiny"), s("P"), Data::Int(5), Data::Empty],
            vec![s("Total"), Data::Empty, Data::Empty, Data::Empty, s("n/a"), Data::Empty],
        ];
        let rows: Vec<&[Data]> = rows.iter().map(Vec::as_slice).collect();
        let t = boardings_table(2025, &rows).unwrap();
        assert_eq!(t[2].1, Col::Text(vec![Some("General Edward Lawrence Logan Intl".into()), Some("Tiny".into())]));
        assert_eq!(t[3].1, Col::Text(vec![Some("large".into()), Some("other".into())]));
        assert_eq!((&t[4].1, &t[5].1), (&Col::Long(vec![Some(20_000_000), Some(5)]), &Col::Long(vec![Some(19), None])));
    }

    #[test]
    fn cats_cells_and_export_layout() {
        assert_eq!(
            (amount("$1,234").unwrap(), amount("($5)").unwrap(), amount(" - ").unwrap()),
            (Some(1234.0), Some(-5.0), None)
        );
        assert!(amount("abc").is_err());
        assert_eq!(
            (us_date("06/30/2025").unwrap(), us_date("2025").unwrap()),
            (Some(days_from_civil(2025, 6, 30)), None)
        );
        // Columns are found by name; the export's header line starts with "Year".
        let header = CATS_TEXT.iter().chain(CATS_MONEY.iter().map(|(_, h)| h)).chain(&CATS_TAIL);
        let header: Vec<String> = header.filter(|h| **h != "Year").map(|h| format!("\"{h}\"")).collect();
        let text = format!(
            "Form 127\r\nAs of today\r\n\r\n\"Year\",{}\r\n2025,bos,Logan,MA,L,06/30/2025,07/01/2025,1,2,3,4,5,6,7,8\r\n",
            header.join(",")
        );
        let rows = cats_rows(&text).unwrap();
        assert_eq!(
            (rows.len(), rows[0][0].as_str(), rows[0][4].as_str(), rows[0][14].as_str()),
            (1, "bos", "2025", "8")
        );
    }

    #[test]
    fn ourairports_filters_joins_and_writes_nulls() {
        let airports = us_airports(strings(&[
            "SFO,KSFO,San Francisco Intl,San Francisco,US-CA,large_airport,yes,37.6,-122.4,US",
            "BOS,KBOS,Logan,Boston,US-MA,large_airport,yes,42.4,-71.0,US",
            ",K00,No IATA,X,US-CA,small_airport,no,1,1,US",
            "OLD,KOLD,Closed,X,US-CA,closed,no,1,1,US",
            "YYZ,CYYZ,Toronto,Toronto,CA-ON,large_airport,yes,43.7,-79.6,CA",
        ]));
        assert_eq!(airports.iter().map(|a| a[0].as_str()).collect::<Vec<_>>(), ["BOS", "SFO"]);
        let t = runways_table(
            &airports,
            strings(&[
                "KSFO,10L,28R,11870,asph,0",
                "KSFO,H1,,50,,",
                "KBOS,4R,22L,10005,GRVL,0",
                "KBOS,9,27,7000,CON,1",
            ]),
        );
        assert_eq!(t[1].1, Col::Text(vec![Some("4R/22L".into()), Some("10L/28R".into()), None]));
        assert_eq!(t[4].1, Col::Bool(vec![Some(false), Some(true), None]));
        let path = std::env::temp_dir().join(format!("v3-runways-{}.parquet", std::process::id()));
        assert_eq!(super::super::write_parquet(&path, &t).unwrap(), 3);
        let reader = parquet::file::reader::SerializedFileReader::new(fs::File::open(&path).unwrap()).unwrap();
        let rows: Vec<_> =
            parquet::file::reader::FileReader::get_row_iter(&reader, None).unwrap().map(|r| r.unwrap()).collect();
        fs::remove_file(&path).unwrap();
        assert_eq!(
            rows[2].to_string(),
            "{airport: \"SFO\", runway: null, length_ft: 50, surface: null, hard_surface: null}"
        );
    }
}
