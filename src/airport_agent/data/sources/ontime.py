"""BTS Reporting Carrier On-Time Performance: every domestic flight of the large US carriers.

Source: https://www.transtats.bts.gov/ (monthly pre-zipped files, ~30 MB each)
Each month is reduced to one row per route (origin, destination): flight counts, distance, and the
sums needed to compute average taxi-out time and departure delay later. Sums rather than averages
are stored so that any later aggregation (by airport, by quarter) stays exact.

Coverage caveat: only carriers above the DOT reporting threshold, domestic flights only.
"""

from __future__ import annotations

import tempfile
import zipfile
from datetime import date
from pathlib import Path

import duckdb

from airport_agent.data.http import Fetcher
from airport_agent.data.sources import SourceInfo

URL_TEMPLATE = (
    "https://transtats.bts.gov/PREZIP/"
    "On_Time_Reporting_Carrier_On_Time_Performance_1987_present_{year}_{month}.zip"
)
PAGE_URL = "https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ"
MONTHS = 12  # a trailing twelve months cancels out seasonality
MAX_LAG_MONTHS = 8  # how far back to look for the newest published month

_ROUTE_MONTH_SQL = """
SELECT
    Origin AS origin,
    Dest AS dest,
    make_date(TRY_CAST(Year AS INTEGER), TRY_CAST(Month AS INTEGER), 1) AS month,
    count(*) AS flights,
    sum(TRY_CAST(Cancelled AS DOUBLE))::BIGINT AS cancelled,
    avg(TRY_CAST(Distance AS DOUBLE)) AS distance_mi,
    sum(TRY_CAST(TaxiOut AS DOUBLE)) AS taxi_out_min_sum,
    count(TRY_CAST(TaxiOut AS DOUBLE)) AS taxi_out_n,
    sum(TRY_CAST(DepDelayMinutes AS DOUBLE)) AS dep_delay_min_sum,
    count(TRY_CAST(DepDelayMinutes AS DOUBLE)) AS dep_delay_n,
    sum(TRY_CAST(DepDel15 AS DOUBLE))::BIGINT AS dep_delayed_15
FROM read_csv(?, header = true, all_varchar = true)
GROUP BY ALL
"""


def month_url(month: date) -> str:
    return URL_TEMPLATE.format(year=month.year, month=month.month)


def _previous(month: date) -> date:
    return date(month.year - 1, 12, 1) if month.month == 1 else date(month.year, month.month - 1, 1)


def latest_months(fetcher: Fetcher, today: date, count: int = MONTHS) -> list[date]:
    """The newest ``count`` published months, oldest first."""
    candidate = date(today.year, today.month, 1)
    for _ in range(MAX_LAG_MONTHS):
        candidate = _previous(candidate)
        if fetcher.exists(month_url(candidate)):
            break
    else:
        raise RuntimeError(
            f"no On-Time file published in the {MAX_LAG_MONTHS} months before {today}"
        )
    months = [candidate]
    while len(months) < count:
        months.append(_previous(months[-1]))
    return sorted(months)


def _load_month(con: duckdb.DuckDBPyConnection, archive: Path) -> None:
    with zipfile.ZipFile(archive) as bundle, tempfile.TemporaryDirectory() as workdir:
        member = next(name for name in bundle.namelist() if name.lower().endswith(".csv"))
        extracted = bundle.extract(member, workdir)
        con.execute(f"INSERT INTO ontime_route_month {_ROUTE_MONTH_SQL}", [extracted])


def load(con: duckdb.DuckDBPyConnection, fetcher: Fetcher, *, today: date) -> SourceInfo:
    months = latest_months(fetcher, today)
    con.execute(
        """
        CREATE OR REPLACE TABLE ontime_route_month (
            origin VARCHAR, dest VARCHAR, month DATE,
            flights BIGINT, cancelled BIGINT, distance_mi DOUBLE,
            taxi_out_min_sum DOUBLE, taxi_out_n BIGINT,
            dep_delay_min_sum DOUBLE, dep_delay_n BIGINT, dep_delayed_15 BIGINT
        )
        """
    )
    for month in months:
        _load_month(con, fetcher.download(month_url(month), suffix=".zip"))
    # GROUP BY returns rows in no set order: sort, so the same data always writes the same file.
    con.execute(
        "CREATE OR REPLACE TABLE ontime_route_month AS "
        "SELECT * FROM ontime_route_month ORDER BY month, origin, dest"
    )
    return SourceInfo(
        table="ontime_route_month",
        title="Reporting Carrier On-Time Performance (1987-present)",
        url=PAGE_URL,
        kind="file",
        coverage=(
            f"{months[0]:%Y-%m} to {months[-1]:%Y-%m} "
            "(monthly, domestic, reporting carriers; summed per route and month)"
        ),
        publisher="U.S. DOT/Bureau of Transportation Statistics",
        updated=fetcher.last_modified(month_url(months[-1])),
    )
