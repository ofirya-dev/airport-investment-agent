//! Shared types: snapshot rows, the KPI table and the context every analytic reads.
//! Months are `year * 12 + (month - 1)` (see [`month_index`]); dates are days since 1970-01-01.

use std::collections::HashMap;
use std::path::PathBuf;

use serde::Serialize;

/// `2026-08` -> `2026 * 12 + 7`.
pub const fn month_index(year: i32, month: u32) -> i32 {
    year * 12 + month as i32 - 1
}

/// `YYYY-MM` label for a month index.
pub fn month_label(index: i32) -> String {
    format!("{:04}-{:02}", index.div_euclid(12), index.rem_euclid(12) + 1)
}

/// Days since 1970-01-01 for a civil date, and back (proleptic Gregorian).
pub fn days_from_civil(y: i32, m: i32, d: i32) -> i32 {
    let y = if m <= 2 { y - 1 } else { y };
    let (era, yoe) = (y.div_euclid(400), y.rem_euclid(400));
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    era * 146_097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719_468
}
pub fn civil_from_days(days: i64) -> (i64, i64, i64) {
    let z = days + 719_468;
    let (era, doe) = (z.div_euclid(146_097), z.rem_euclid(146_097));
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (yoe + era * 400 + i64::from(m <= 2), m, doy - (153 * mp + 2) / 5 + 1)
}

/// `dir`, else `$AIRPORT_DATA_DIR`, else `<repo>/data`.
pub fn data_dir(dir: Option<PathBuf>) -> PathBuf {
    dir.or_else(|| std::env::var_os("AIRPORT_DATA_DIR").map(PathBuf::from))
        .unwrap_or_else(|| PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/../data")))
}

/// Lower-case hex SHA-256 of `bytes` (snapshot files are checked against manifest.json).
pub fn sha256_hex(bytes: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    format!("{:x}", Sha256::digest(bytes))
}

#[derive(Debug, Clone)]
pub struct T100Month {
    pub airport: String,
    pub month: i32,
    pub departures: i64,
    pub passengers: i64,
    pub seats: i64,
    pub avg_distance_mi: Option<f64>,
    pub intl_departures: i64,
    pub intl_avg_distance_mi: Option<f64>,
}

#[derive(Debug, Clone)]
pub struct T100Segment {
    pub origin: String,
    pub dest: String,
    pub month: i32,
    pub distance_mi: f64,
    pub domestic: bool,
    pub service_class: String,
    pub departures: i64,
}

#[derive(Debug, Clone)]
pub struct OntimeRoute {
    pub origin: String,
    pub dest: String,
    pub month: i32,
    pub flights: i64,
    pub cancelled: i64,
    pub distance_mi: f64,
    pub taxi_out_min_sum: f64,
    pub taxi_out_n: i64,
    pub dep_delay_min_sum: f64,
    pub dep_delay_n: i64,
    pub dep_delayed_15: i64,
}

#[derive(Debug, Clone)]
pub struct AirfareMarket {
    pub year: i32,
    pub quarter: i32,
    pub airport_1: String,
    pub airport_2: String,
    pub distance_mi: f64,
    pub passengers_per_day: f64,
    pub avg_fare_usd: f64,
}

#[derive(Debug, Clone)]
pub struct Airport {
    pub airport: String,
    pub icao: Option<String>,
    pub name: String,
    pub city: Option<String>,
    pub state: Option<String>,
}

#[derive(Debug, Clone)]
pub struct Boarding {
    pub airport: String,
    pub hub_class: Option<String>,
    pub enplanements: Option<i64>,
}

#[derive(Debug, Clone)]
pub struct Runway {
    pub airport: String,
    pub hard_surface: bool,
}

/// One FAA Form 5100-127 (CATS) filing.
#[derive(Debug, Clone)]
pub struct CatsFiling {
    pub airport: String, // FAA LOC ID as filed
    pub name: String,
    pub fiscal_year: i32,
    pub operating_revenue_usd: Option<i64>,
    pub operating_expenses_before_depreciation_usd: Option<i64>,
    pub enplanements: Option<i64>,
    pub revenue_per_enplanement: Option<f64>,
}

/// Manifest entry for one snapshot table (provenance shown to users).
#[derive(Debug, Clone, Serialize)]
pub struct Source {
    pub table: String,
    pub title: String,
    pub url: String,
    pub coverage: String,
}

#[derive(Debug, Default)]
pub struct Snapshot {
    pub t100: Vec<T100Month>,
    pub segments: Vec<T100Segment>,
    pub ontime: Vec<OntimeRoute>,
    pub airfare: Vec<AirfareMarket>,
    pub airports: Vec<Airport>,
    pub boardings: Vec<Boarding>,
    pub runways: Vec<Runway>,
    pub cats: Vec<CatsFiling>,
    pub sources: Vec<Source>,
}

/// One sourced limit from `data/reference/binding_constraints.csv`.
#[derive(Debug, Clone, Serialize)]
pub struct BindingConstraint {
    pub airport: String,
    pub kind: String,
    pub limits: String, // flights | passengers | gates | hours | routes
    pub detail: String,
    pub effective: String,
    pub source_title: String,
    pub source_url: String,
    pub checked: String,
}

/// One sourced gate count from `data/reference/terminal_gates.csv`.
#[derive(Debug, Clone, Serialize)]
pub struct GateCount {
    pub airport: String,
    pub gates: i64,
    pub basis: String, // contact | all_passenger | unspecified
    pub definition: String,
    pub effective: String,
    pub source_title: String,
    pub source_url: String,
    pub checked: String,
    pub limitations: String,
}

#[derive(Debug, Default)]
pub struct Reference {
    pub constraints: Vec<BindingConstraint>,
    pub gates: Vec<GateCount>,
}

/// Per-airport KPIs over the trailing twelve months.
#[derive(Debug, Clone, Serialize)]
pub struct Kpis {
    pub airport: String,
    pub name: String,
    pub city: Option<String>,
    pub state: Option<String>,
    pub hub_class: Option<String>,
    pub passengers_t12m: i64,
    pub passengers_prior_t12m: Option<i64>,
    pub passengers_2019: Option<i64>,
    pub growth_yoy: Option<f64>,
    pub vs_2019: Option<f64>,
    pub seats_t12m: i64,
    pub load_factor: Option<f64>,
    pub departures_t12m: i64,
    pub seats_per_departure: Option<f64>,
    pub passengers_per_departure: Option<f64>,
    pub intl_departure_share: Option<f64>,
    pub avg_distance_mi: Option<f64>,
    pub runways: Option<i64>,
    pub departures_per_runway: Option<f64>,
    pub ontime_flights_t12m: Option<i64>,
    pub taxi_out_min: Option<f64>,
    pub dep_delay_min: Option<f64>,
    pub delayed_15_share: Option<f64>,
    pub cancelled_share: Option<f64>,
    pub fare_premium: Option<f64>,
    pub fare_markets: Option<i64>,
}

/// KPIs for every US airport with T-100 traffic. `universe` = airports with at least
/// `kpis::UNIVERSE_MIN_PASSENGERS` T12M passengers (the percentile reference set).
#[derive(Debug, Default)]
pub struct KpiTable {
    pub rows: HashMap<String, Kpis>,
    pub universe: Vec<String>,
    pub t100_month: i32,
    pub ontime_month: i32,
}

/// Everything an analytic or tool needs, loaded once.
#[derive(Debug, Default)]
pub struct Ctx {
    pub snap: Snapshot,
    pub refs: Reference,
    pub kpis: KpiTable,
}

impl Ctx {
    /// Load from `dir`, else `$AIRPORT_DATA_DIR`, else `<repo>/data`.
    pub fn load(dir: Option<PathBuf>) -> anyhow::Result<Ctx> {
        let dir = data_dir(dir);
        let snap = Snapshot::load(&dir.join("snapshot"))?;
        let refs = Reference::load(&dir.join("reference"))?;
        let kpis = KpiTable::build(&snap);
        Ok(Ctx { snap, refs, kpis })
    }
}
