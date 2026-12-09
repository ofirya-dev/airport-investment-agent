//! Snapshot loading: Parquet files listed in manifest.json, sha256-checked.
use std::fs::File;
use std::path::Path;

use anyhow::{Context, Result, bail};
use parquet::file::reader::{FileReader, SerializedFileReader};
use parquet::record::{Field, Row, RowAccessor};
use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::model::*;

#[derive(Deserialize)]
struct Manifest {
    tables: Vec<Entry>,
}

#[derive(Deserialize)]
struct Entry {
    table: String,
    title: String,
    url: String,
    coverage: String,
    file: String,
    sha256: String,
    #[serde(default)]
    supplementary: bool,
}

/// Days since 1970-01-01 -> month index (civil-from-days, proleptic Gregorian).
fn month_of(days: i32) -> i32 {
    let z = days + 719_468;
    let (era, doe) = (z.div_euclid(146_097), z.rem_euclid(146_097));
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let mp = (5 * (doe - (365 * yoe + yoe / 4 - yoe / 100)) + 2) / 153;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    month_index(yoe + era * 400 + i32::from(month <= 2), month as u32)
}

/// Read every row of a Parquet file; `make` gets the row and the positions of `cols`.
fn read<T>(path: &Path, cols: &[&str], make: impl Fn(&Row, &[usize]) -> Result<T>) -> Result<Vec<T>> {
    let reader = SerializedFileReader::new(File::open(path)?)?;
    let schema = reader.metadata().file_metadata().schema_descr();
    let at = cols
        .iter()
        .map(|c| {
            let found = schema.columns().iter().position(|d| d.name() == *c);
            found.with_context(|| format!("{}: no column {c}", path.display()))
        })
        .collect::<Result<Vec<_>>>()?;
    reader.get_row_iter(None)?.map(|row| make(&row?, &at)).collect()
}

// Null-tolerant accessors: a null cell reads as None (callers pick the default).
fn text(r: &Row, i: usize) -> Option<String> {
    r.get_string(i).ok().cloned()
}
fn long(r: &Row, i: usize) -> Option<i64> {
    r.get_long(i).ok()
}
fn real(r: &Row, i: usize) -> Option<f64> {
    r.get_double(i).ok()
}
/// DATE cell as days since 1970-01-01 (the row API has no accessor for it).
fn date(r: &Row, i: usize) -> Result<i32> {
    match r.get_column_iter().nth(i) {
        Some((_, Field::Date(days))) => Ok(*days),
        other => bail!("column {i}: expected a date, got {other:?}"),
    }
}
fn need(r: &Row, i: usize) -> Result<String> {
    Ok(r.get_string(i)?.clone())
}

impl Snapshot {
    pub fn load(dir: &Path) -> Result<Snapshot> {
        let manifest = std::fs::read(dir.join("manifest.json"))
            .with_context(|| format!("no snapshot manifest in {}", dir.display()))?;
        let manifest: Manifest = serde_json::from_slice(&manifest)?;
        let mut s = Snapshot::default();
        for e in manifest.tables {
            let path = dir.join(&e.file);
            if e.supplementary && !path.exists() {
                continue; // optional data: analytics that use it fall back
            }
            let bytes = std::fs::read(&path).with_context(|| format!("reading {}", path.display()))?;
            if format!("{:x}", Sha256::digest(&bytes)) != e.sha256 {
                bail!("{}: sha256 does not match manifest.json", e.file);
            }
            let p = path.as_path();
            match e.table.as_str() {
                "t100_airport_month" => {
                    let cols = [
                        "airport",
                        "month",
                        "departures",
                        "passengers",
                        "seats",
                        "avg_distance_mi",
                        "intl_departures",
                        "intl_avg_distance_mi",
                    ];
                    s.t100 = read(p, &cols, |r, c| {
                        Ok(T100Month {
                            airport: need(r, c[0])?,
                            month: month_of(date(r, c[1])?),
                            departures: long(r, c[2]).unwrap_or(0),
                            passengers: long(r, c[3]).unwrap_or(0),
                            seats: long(r, c[4]).unwrap_or(0),
                            avg_distance_mi: real(r, c[5]),
                            intl_departures: long(r, c[6]).unwrap_or(0),
                            intl_avg_distance_mi: real(r, c[7]),
                        })
                    })?;
                }
                "t100_segment_month" => {
                    let cols = ["origin", "dest", "month", "distance_mi", "domestic", "service_class", "departures"];
                    s.segments = read(p, &cols, |r, c| {
                        Ok(T100Segment {
                            origin: need(r, c[0])?,
                            dest: need(r, c[1])?,
                            month: month_of(date(r, c[2])?),
                            distance_mi: real(r, c[3]).unwrap_or(0.0),
                            domestic: r.get_bool(c[4])?,
                            service_class: text(r, c[5]).unwrap_or_default(),
                            departures: long(r, c[6]).unwrap_or(0),
                        })
                    })?;
                }
                "ontime_route_month" => {
                    let cols = [
                        "origin",
                        "dest",
                        "month",
                        "flights",
                        "cancelled",
                        "distance_mi",
                        "taxi_out_min_sum",
                        "taxi_out_n",
                        "dep_delay_min_sum",
                        "dep_delay_n",
                        "dep_delayed_15",
                    ];
                    s.ontime = read(p, &cols, |r, c| {
                        Ok(OntimeRoute {
                            origin: need(r, c[0])?,
                            dest: need(r, c[1])?,
                            month: month_of(date(r, c[2])?),
                            flights: long(r, c[3]).unwrap_or(0),
                            cancelled: long(r, c[4]).unwrap_or(0),
                            distance_mi: real(r, c[5]).unwrap_or(0.0),
                            taxi_out_min_sum: real(r, c[6]).unwrap_or(0.0),
                            taxi_out_n: long(r, c[7]).unwrap_or(0),
                            dep_delay_min_sum: real(r, c[8]).unwrap_or(0.0),
                            dep_delay_n: long(r, c[9]).unwrap_or(0),
                            dep_delayed_15: long(r, c[10]).unwrap_or(0),
                        })
                    })?;
                }
                "airfare_market" => {
                    let cols = [
                        "year",
                        "quarter",
                        "airport_1",
                        "airport_2",
                        "distance_mi",
                        "passengers_per_day",
                        "avg_fare_usd",
                    ];
                    s.airfare = read(p, &cols, |r, c| {
                        Ok(AirfareMarket {
                            year: r.get_int(c[0])?,
                            quarter: r.get_int(c[1])?,
                            airport_1: need(r, c[2])?,
                            airport_2: need(r, c[3])?,
                            distance_mi: real(r, c[4]).unwrap_or(0.0),
                            passengers_per_day: real(r, c[5]).unwrap_or(0.0),
                            avg_fare_usd: real(r, c[6]).unwrap_or(0.0),
                        })
                    })?;
                }
                "airports" => {
                    s.airports = read(p, &["airport", "icao", "name", "city", "state"], |r, c| {
                        Ok(Airport {
                            airport: need(r, c[0])?,
                            icao: text(r, c[1]),
                            name: text(r, c[2]).unwrap_or_default(),
                            city: text(r, c[3]),
                            state: text(r, c[4]),
                        })
                    })?;
                }
                "faa_boardings" => {
                    s.boardings = read(p, &["airport", "hub_class", "enplanements"], |r, c| {
                        Ok(Boarding { airport: need(r, c[0])?, hub_class: text(r, c[1]), enplanements: long(r, c[2]) })
                    })?;
                }
                "runways" => {
                    s.runways = read(p, &["airport", "hard_surface"], |r, c| {
                        Ok(Runway { airport: need(r, c[0])?, hard_surface: r.get_bool(c[1]).unwrap_or(false) })
                    })?;
                }
                "cats_financials" => {
                    let cols = [
                        "airport",
                        "name",
                        "fiscal_year",
                        "fiscal_year_end",
                        "operating_revenue_usd",
                        "aeronautical_revenue_usd",
                        "non_aeronautical_revenue_usd",
                        "passenger_airline_revenue_usd",
                        "operating_expenses_usd",
                        "operating_expenses_before_depreciation_usd",
                        "enplanements",
                        "revenue_per_enplanement",
                    ];
                    s.cats = read(p, &cols, |r, c| {
                        Ok(CatsFiling {
                            airport: need(r, c[0])?,
                            name: text(r, c[1]).unwrap_or_default(),
                            fiscal_year: r.get_int(c[2])?,
                            fiscal_year_end: date(r, c[3]).ok(),
                            operating_revenue_usd: long(r, c[4]),
                            aeronautical_revenue_usd: long(r, c[5]),
                            non_aeronautical_revenue_usd: long(r, c[6]),
                            passenger_airline_revenue_usd: long(r, c[7]),
                            operating_expenses_usd: long(r, c[8]),
                            operating_expenses_before_depreciation_usd: long(r, c[9]),
                            enplanements: long(r, c[10]),
                            revenue_per_enplanement: real(r, c[11]),
                        })
                    })?;
                }
                other => bail!("manifest.json lists unknown table {other}"),
            }
            s.sources.push(Source { table: e.table, title: e.title, url: e.url, coverage: e.coverage });
        }
        Ok(s)
    }
}

/// The real snapshot, loaded once for unit tests.
#[cfg(test)]
pub fn test_ctx() -> &'static Ctx {
    static CTX: std::sync::OnceLock<Ctx> = std::sync::OnceLock::new();
    CTX.get_or_init(|| {
        let data_dir = Path::new(concat!(env!("CARGO_MANIFEST_DIR"), "/../data")).to_path_buf();
        let snap = Snapshot::load(&data_dir.join("snapshot")).unwrap();
        let refs = Reference::load(&data_dir.join("reference")).unwrap();
        let kpis = KpiTable::build(&snap);
        Ctx { data_dir, snap, refs, kpis }
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn loads_every_manifest_table() {
        let s = &test_ctx().snap;
        let sizes = [
            s.segments.len(),
            s.t100.len(),
            s.ontime.len(),
            s.airfare.len(),
            s.boardings.len(),
            s.airports.len(),
            s.cats.len(),
        ];
        assert_eq!(sizes, [212_229, 83_338, 70_927, 8281, 516, 2036, 434]);
        assert_eq!(s.sources.len(), 8);
        assert_eq!(s.t100.iter().map(|r| r.month).max(), Some(month_index(2026, 8)));
        assert_eq!(s.t100.iter().map(|r| r.month).min(), Some(month_index(2019, 1)));
        let bos = s.cats.iter().find(|f| f.airport == "BOS").unwrap();
        assert_eq!(bos.fiscal_year_end, Some(20_269)); // 2025-06-30
        assert_eq!(s.cats.iter().filter(|f| f.revenue_per_enplanement.is_none()).count(), 114);
    }

    #[test]
    fn month_of_handles_epoch_and_leap_days() {
        assert_eq!(month_of(0), month_index(1970, 1));
        assert_eq!(month_of(-1), month_index(1969, 12));
        assert_eq!(month_of(19_782), month_index(2024, 2)); // 2024-02-29
        assert_eq!(month_of(19_783), month_index(2024, 3));
    }

    #[test]
    fn sha_mismatch_is_an_error() {
        let dir = std::env::temp_dir().join(format!("v3-sha-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("runways.parquet"), b"x").unwrap();
        let entry = |extra: &str| {
            format!(
                r#"{{"tables":[{{"table":"runways","title":"","url":"","coverage":"","file":"{extra}runways.parquet","sha256":"00"{}}}]}}"#,
                if extra.is_empty() { "" } else { r#","supplementary":true"# }
            )
        };
        std::fs::write(dir.join("manifest.json"), entry("")).unwrap();
        assert!(Snapshot::load(&dir).unwrap_err().to_string().contains("sha256"));
        std::fs::write(dir.join("manifest.json"), entry("missing-")).unwrap();
        assert!(Snapshot::load(&dir).unwrap().runways.is_empty());
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
