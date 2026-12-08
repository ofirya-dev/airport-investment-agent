"""A small synthetic snapshot with round numbers, so expected KPIs can be computed by hand.

Latest month is 2026-08, so the trailing twelve months are 2025-09..2026-08 and the prior twelve
are 2024-09..2025-08. Every airport has flat monthly traffic unless noted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.data.http import Fetcher
from airport_agent.data.snapshot import build
from airport_agent.data.sources import SourceInfo
from airport_agent.evals.golden import REPO_ROOT


@dataclass(frozen=True)
class Spec:
    state: str
    pax: int  # per month, current twelve months
    pax_prior: int  # per month, prior twelve months
    seats: int  # per month
    deps: int  # per month, all carriers
    runways: int
    taxi_out: float
    delay: float
    delayed_share: float
    intl_deps: int = 0
    intl_distance: float = 0.0
    peak_pax: int | None = None  # replaces pax in July and August, to model a summer peak
    name: str = ""
    city: str = ""


SPECS: dict[str, Spec] = {
    "BOS": Spec(
        "MA",
        1_200_000,
        1_000_000,
        1_500_000,
        12_000,
        4,
        20.0,
        15.0,
        0.25,
        name="Boston Logan International Airport",
        city="Boston",
    ),
    "PVD": Spec(
        "RI",
        150_000,
        150_000,
        200_000,
        1_500,
        2,
        12.0,
        8.0,
        0.15,
        name="Rhode Island T. F. Green International Airport",
        city="Warwick",
    ),
    "PWM": Spec(
        "ME",
        100_000,
        80_000,
        110_000,
        1_000,
        2,
        11.0,
        9.0,
        0.18,
        name="Portland International Jetport",
        city="Portland",
    ),
    "XSM": Spec(
        "MA", 2_000, 2_000, 4_000, 60, 1, 10.0, 5.0, 0.10, name="Small Field", city="Smalltown"
    ),
    "LAX": Spec(
        "CA",
        3_000_000,
        2_900_000,
        3_600_000,
        25_000,
        4,
        22.0,
        14.0,
        0.22,
        name="Los Angeles International Airport",
        city="Los Angeles",
        intl_deps=3_000,
        intl_distance=5_500.0,
    ),
    "SNA": Spec(
        "CA",
        450_000,
        430_000,
        540_000,
        3_500,
        1,
        14.0,
        10.0,
        0.18,
        name="John Wayne Airport",
        city="Santa Ana",
    ),
    "LGB": Spec(
        "CA",
        150_000,
        140_000,
        190_000,
        1_200,
        3,
        10.0,
        7.0,
        0.12,
        name="Long Beach Airport",
        city="Long Beach",
    ),
    "ANC": Spec(
        "AK",
        200_000,
        190_000,
        250_000,
        9_000,
        3,
        15.0,
        9.0,
        0.15,
        name="Ted Stevens Anchorage International Airport",
        city="Anchorage",
        intl_deps=1_000,
        intl_distance=4_300.0,
    ),
    "SFO": Spec(
        "CA",
        2_000_000,
        1_900_000,
        2_400_000,
        17_000,
        4,
        21.0,
        18.0,
        0.28,
        name="San Francisco International Airport",
        city="San Francisco",
        peak_pax=2_300_000,
    ),
}

# Domestic On-Time routes per month: (origin, dest, distance, flights per month)
ROUTES = [
    ("ANC", "SEA", 1_448.0, 300),
    ("ANC", "ORD", 2_846.0, 30),
    ("ANC", "ATL", 3_417.0, 10),
    ("ANC", "IAH", 3_266.0, 10),
    ("BOS", "SFO", 2_704.0, 400),
    ("LAX", "JFK", 2_475.0, 800),
    ("SNA", "SFO", 372.0, 200),
    ("SFO", "BOS", 2_704.0, 400),
    ("PVD", "BOS", 61.0, 10),
]

# DOT markets: (airport_1, airport_2, distance, passengers per day, fare)
MARKETS = [
    ("BOS", "SFO", 2_704.0, 2_000.0, 400.0),
    ("LAX", "SFO", 337.0, 3_000.0, 120.0),
    ("SFO", "SNA", 372.0, 800.0, 220.0),  # expensive for the distance
    ("ANC", "SEA", 1_448.0, 500.0, 250.0),
    ("BOS", "PVD", 61.0, 10.0, 80.0),
]


def _months(start: date, count: int) -> list[date]:
    out = []
    index = start.year * 12 + start.month - 1
    for i in range(count):
        out.append(date((index + i) // 12, (index + i) % 12 + 1, 1))
    return out


def _load_fixture(con: duckdb.DuckDBPyConnection, _f: Fetcher, _today: date) -> list[SourceInfo]:
    current = _months(date(2025, 9, 1), 12)
    prior = _months(date(2024, 9, 1), 12)
    t100 = []
    for code, s in SPECS.items():
        for month in current:
            pax = s.peak_pax if s.peak_pax and month.month in (7, 8) else s.pax
            t100.append((code, month, s.deps, pax, s.seats, s.intl_deps, s.intl_distance))
        for month in prior:
            t100.append((code, month, s.deps, s.pax_prior, s.seats, s.intl_deps, s.intl_distance))
        t100.append((code, date(2019, 6, 1), s.deps * 12, s.pax_prior * 12, s.seats * 12, 0, 0.0))
    con.execute(
        "CREATE TABLE t100_airport_month (airport VARCHAR, month DATE, departures BIGINT, "
        "passengers BIGINT, seats BIGINT, intl_departures BIGINT, intl_avg_distance_mi DOUBLE)"
    )
    con.executemany("INSERT INTO t100_airport_month VALUES (?, ?, ?, ?, ?, ?, ?)", t100)
    con.execute("ALTER TABLE t100_airport_month ADD COLUMN avg_distance_mi DOUBLE DEFAULT 1000.0")

    ontime = []
    for origin, dest, distance, flights in ROUTES:
        s = SPECS[origin]
        for month in current:
            ontime.append(
                (
                    origin,
                    dest,
                    month,
                    flights,
                    0,
                    distance,
                    s.taxi_out * flights,
                    flights,
                    s.delay * flights,
                    flights,
                    round(s.delayed_share * flights),
                )
            )
    con.execute(
        "CREATE TABLE ontime_route_month (origin VARCHAR, dest VARCHAR, month DATE, "
        "flights BIGINT, cancelled BIGINT, distance_mi DOUBLE, taxi_out_min_sum DOUBLE, "
        "taxi_out_n BIGINT, dep_delay_min_sum DOUBLE, dep_delay_n BIGINT, dep_delayed_15 BIGINT)"
    )
    con.executemany("INSERT INTO ontime_route_month VALUES (?,?,?,?,?,?,?,?,?,?,?)", ontime)

    con.execute(
        "CREATE TABLE airfare_market (year INTEGER, quarter INTEGER, airport_1 VARCHAR, "
        "airport_2 VARCHAR, distance_mi DOUBLE, passengers_per_day DOUBLE, avg_fare_usd DOUBLE)"
    )
    con.executemany(
        "INSERT INTO airfare_market VALUES (2026, 1, ?, ?, ?, ?, ?)", [list(m) for m in MARKETS]
    )
    con.execute(
        "CREATE TABLE airports (airport VARCHAR, icao VARCHAR, name VARCHAR, city VARCHAR, "
        "state VARCHAR)"
    )
    con.executemany(
        "INSERT INTO airports VALUES (?, ?, ?, ?, ?)",
        [(c, "K" + c, s.name or c, s.city or c, s.state) for c, s in SPECS.items()],
    )
    con.execute("CREATE TABLE runways (airport VARCHAR, runway VARCHAR, hard_surface BOOLEAN)")
    con.executemany(
        "INSERT INTO runways VALUES (?, ?, true)",
        [(c, f"R{i}") for c, s in SPECS.items() for i in range(s.runways)],
    )
    con.execute("CREATE TABLE faa_boardings (airport VARCHAR, hub_class VARCHAR)")
    con.executemany(
        "INSERT INTO faa_boardings VALUES (?, ?)",
        [("BOS", "large"), ("LAX", "large"), ("SFO", "large"), ("SNA", "medium")],
    )
    tables = [
        "t100_airport_month",
        "ontime_route_month",
        "airfare_market",
        "airports",
        "runways",
        "faa_boardings",
    ]
    return [SourceInfo(t, t, "https://example.test", "api", "fixture") for t in tables]


@pytest.fixture(scope="session")
def snapshot_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("analytics")
    out = root / "snapshot"
    build(out, Fetcher(root / "cache"), today=date(2026, 12, 6), loaders=[_load_fixture])
    return out


@pytest.fixture(scope="session")
def table(snapshot_dir: Path) -> KpiTable:
    return KpiTable(Store(snapshot_dir))


@pytest.fixture(scope="session")
def real_table() -> KpiTable:
    """The committed data snapshot, which the golden set and the real-figure tests use."""
    return KpiTable(Store(REPO_ROOT / "data" / "snapshot"))
