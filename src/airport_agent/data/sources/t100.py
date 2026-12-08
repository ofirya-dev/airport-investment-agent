"""BTS T-100 Segment Summary by origin airport: monthly traffic per US airport.

Source: https://data.bts.gov/Aviation/AFF-T100-Segment-Summary-By-Origin-Airport/r495-tyji
Counts include all-cargo carriers, which matters at cargo hubs such as Anchorage.
"""

from __future__ import annotations

import duckdb

from airport_agent.data.http import Fetcher
from airport_agent.data.socrata import dataset_info, fetch_csv
from airport_agent.data.sources import SourceInfo

RESOURCE_URL = "https://data.bts.gov/resource/r495-tyji.csv"
PAGE_URL = "https://data.bts.gov/d/r495-tyji"
FIRST_MONTH = "2019-01-01"  # 2019 is the pre-pandemic baseline used for context
# The portal's own name and publisher, used if its metadata cannot be read at refresh time.
NAME = "AFF - T100 Segment Summary By Origin Airport"
PUBLISHER = "U.S. DOT/Bureau of Transportation Statistics"

# Socrata field -> snapshot column. Socrata truncates long names, hence outbound_international_N.
COLUMNS = {
    "origin_airport_code": "airport",
    "reporting_month": "month",
    "total_departures": "departures",
    "total_passengers": "passengers",
    "total_seats": "seats",
    "total_distance_flight_sm": "avg_distance_mi",
    "total_freight_lbs": "freight_lbs",
    "domestic_departures": "dom_departures",
    "domestic_passengers": "dom_passengers",
    "domestic_seats": "dom_seats",
    "domestic_distance_flight": "dom_avg_distance_mi",
    "outbound_international": "intl_departures",
    "outbound_international_1": "intl_passengers",
    "outbound_international_seats": "intl_seats",
    "outbound_international_3": "intl_avg_distance_mi",
}
_FLOATS = {"avg_distance_mi", "dom_avg_distance_mi", "intl_avg_distance_mi"}


def load(con: duckdb.DuckDBPyConnection, fetcher: Fetcher) -> SourceInfo:
    pages = fetch_csv(
        fetcher,
        RESOURCE_URL,
        select=",".join(COLUMNS),
        where=f"reporting_month >= '{FIRST_MONTH}T00:00:00'",
        order="origin_airport_code,reporting_month",
    )
    files = [p.as_posix() for p in pages]
    casts = []
    for field, column in COLUMNS.items():
        if column == "airport":
            casts.append(f"{field} AS airport")
        elif column == "month":
            casts.append(f"CAST(substr({field}, 1, 10) AS DATE) AS month")
        else:
            sql_type = "DOUBLE" if column in _FLOATS else "BIGINT"
            value = f"TRY_CAST(NULLIF({field}, '') AS {sql_type})"
            if column in _FLOATS:
                # An empty average distance is unknown, not zero miles: keep it NULL.
                casts.append(f"{value} AS {column}")
            else:
                # An empty count means none, e.g. international columns at airports with no
                # international service.
                casts.append(f"COALESCE({value}, 0) AS {column}")
    con.execute(
        f"""
        CREATE OR REPLACE TABLE t100_airport_month AS
        SELECT {", ".join(casts)}
        FROM read_csv(?, header = true, all_varchar = true)
        WHERE origin_airport_code IS NOT NULL
        ORDER BY airport, month
        """,
        [files],
    )
    first, last = con.execute(
        "SELECT strftime(min(month), '%Y-%m'), strftime(max(month), '%Y-%m') "
        "FROM t100_airport_month"
    ).fetchone() or (None, None)
    meta = dataset_info(fetcher, RESOURCE_URL)
    return SourceInfo(
        table="t100_airport_month",
        title=(meta and meta.name) or NAME,
        url=PAGE_URL,
        kind="api",
        coverage=f"{first} to {last} (monthly)",
        publisher=(meta and meta.publisher) or PUBLISHER,
        updated=meta.updated if meta else None,
    )
