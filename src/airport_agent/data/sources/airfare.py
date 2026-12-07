"""DOT Consumer Airfare Report, Table 1a: domestic airport-pair markets with fares and traffic.

Source: https://data.transportation.gov/Aviation/Consumer-Airfare-Report-Table-1a-All-U-S-Airport-Pa/tfrh-tu9e
Used for pricing power: fares well above what a route's distance predicts point to constrained
supply. Markets are non-directional (airport_1/airport_2) and cover the larger domestic markets.
"""

from __future__ import annotations

from datetime import date

import duckdb

from airport_agent.data.http import Fetcher
from airport_agent.data.socrata import dataset_info, fetch_csv
from airport_agent.data.sources import SourceInfo

RESOURCE_URL = "https://data.transportation.gov/resource/tfrh-tu9e.csv"
PAGE_URL = "https://data.transportation.gov/d/tfrh-tu9e"
QUARTERS = 4
# The portal's own name and publisher, used if its metadata cannot be read at refresh time.
NAME = "Consumer Airfare Report: Table 1a - All U.S. Airport Pair Markets"
PUBLISHER = (
    "Department of Transportation Office of the Assistant Secretary for Aviation and "
    "International Affairs"
)


def load(con: duckdb.DuckDBPyConnection, fetcher: Fetcher, *, today: date) -> SourceInfo:
    # The report lags by two to three quarters, so two calendar years always hold four quarters.
    pages = fetch_csv(
        fetcher,
        RESOURCE_URL,
        select="year,quarter,airport_1,airport_2,nsmiles,passengers,fare",
        where=f"year >= {today.year - 2}",
        order="year,quarter,airport_1,airport_2",
    )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE airfare_market AS
        WITH typed AS (
            SELECT
                CAST(year AS INTEGER) AS year,
                CAST(quarter AS INTEGER) AS quarter,
                airport_1,
                airport_2,
                CAST(nsmiles AS DOUBLE) AS distance_mi,
                CAST(passengers AS DOUBLE) AS passengers_per_day,
                CAST(fare AS DOUBLE) AS avg_fare_usd
            FROM read_csv(?, header = true, all_varchar = true)
        ),
        latest AS (
            SELECT DISTINCT year, quarter FROM typed ORDER BY year DESC, quarter DESC
            LIMIT {QUARTERS}
        )
        SELECT typed.* FROM typed JOIN latest USING (year, quarter)
        ORDER BY year, quarter, airport_1, airport_2
        """,
        [[p.as_posix() for p in pages]],
    )
    first, last = con.execute(
        "SELECT min(year || '-Q' || quarter), max(year || '-Q' || quarter) FROM airfare_market"
    ).fetchone() or (None, None)
    meta = dataset_info(fetcher, RESOURCE_URL)
    return SourceInfo(
        table="airfare_market",
        title=(meta and meta.name) or NAME,
        url=PAGE_URL,
        kind="api",
        coverage=f"{first} to {last} (quarterly, domestic)",
        publisher=(meta and meta.publisher) or PUBLISHER,
        updated=meta.updated if meta else None,
    )
