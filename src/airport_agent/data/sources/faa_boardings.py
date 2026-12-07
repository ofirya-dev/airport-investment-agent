"""FAA Passenger Boarding (Enplanement) Data: official annual enplanements and hub class.

Source: https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger
The hub class (large, medium, small, nonhub) is shown with each airport so a reader can see its
size class; scores use national percentiles, not hub-class peer groups (a peer-group view is a
possible extension).
"""

from __future__ import annotations

import warnings
from datetime import date

import duckdb
import openpyxl

from airport_agent.data.http import Fetcher, FetchError
from airport_agent.data.sources import SourceInfo

URL_TEMPLATE = (
    "https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger/"
    "arp-cy{year}-commercial-service-enplanements.xlsx"
)
PAGE_URL = "https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger"
HUB_CLASSES = {"L": "large", "M": "medium", "S": "small", "N": "nonhub"}

Row = tuple[object, ...]


def _download_latest(fetcher: Fetcher, today: date) -> tuple[int, list[Row]]:
    # Calendar-year data is published in the second half of the following year.
    for year in (today.year - 1, today.year - 2):
        try:
            path = fetcher.download(URL_TEMPLATE.format(year=year), suffix=".xlsx")
        except FetchError:
            continue
        with warnings.catch_warnings():
            # The FAA workbook has a print header openpyxl cannot parse; it is irrelevant here.
            # In read-only mode the warning fires while rows are read, so both steps sit inside.
            warnings.filterwarnings("ignore", message="Cannot parse header or footer")
            workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
            rows: list[Row] = list(workbook.worksheets[0].iter_rows(values_only=True))
        workbook.close()
        return year, rows
    raise FetchError(f"no FAA enplanement workbook for {today.year - 1} or {today.year - 2}")


def _column(header: list[str], prefix: str) -> int:
    return next(i for i, name in enumerate(header) if name.startswith(prefix))


def _count(value: object) -> int | None:
    return int(value) if isinstance(value, int | float) else None


def load(con: duckdb.DuckDBPyConnection, fetcher: Fetcher, *, today: date) -> SourceInfo:
    year, rows = _download_latest(fetcher, today)
    header = [str(cell).strip() if cell is not None else "" for cell in rows[0]]
    locid, state, name, hub = (header.index(c) for c in ("Locid", "ST", "Airport Name", "Hub"))
    current = _column(header, f"CY {year % 100:02d}")
    previous = _column(header, f"CY {(year - 1) % 100:02d}")

    records = [
        (
            str(row[locid]).strip(),
            str(row[state]).strip(),
            str(row[name]).strip(),
            HUB_CLASSES.get(str(row[hub]).strip(), "other"),
            _count(row[current]),
            _count(row[previous]),
        )
        for row in rows[1:]
        if row[locid] and _count(row[current]) is not None
    ]
    con.execute(
        """
        CREATE OR REPLACE TABLE faa_boardings (
            airport VARCHAR, state VARCHAR, name VARCHAR, hub_class VARCHAR,
            enplanements BIGINT, enplanements_prior_year BIGINT
        )
        """
    )
    con.executemany("INSERT INTO faa_boardings VALUES (?, ?, ?, ?, ?, ?)", records)
    return SourceInfo(
        table="faa_boardings",
        title="Passenger Boarding (Enplanement) and All-Cargo Data for U.S. Airports",
        url=PAGE_URL,
        kind="file",
        coverage=f"CY{year} (annual, commercial service airports)",
        publisher="Federal Aviation Administration",
        updated=fetcher.last_modified(URL_TEMPLATE.format(year=year)),
    )
