"""FAA CATS Form 5100-127: each airport's operating revenue and enplanements per fiscal year.

Source: https://cats.airports.faa.gov/reports (Certification Activity Tracking System, "Public
Financial Reports", Individual Airports, Form 127, "Export to CSV").

CATS has no download URL or API. The reports page is an interactive app that builds the CSV in
the browser, one export per FAA region (an export needs an airport, a region or a state). The
nine regional exports for a fiscal year are therefore saved by hand from that page into
``data/raw/cats/form127_fy<year>_<region>.csv`` and committed; this module only parses them. To
update: on the reports page pick the year, a region, tick "Export to CSV", "Search Form 127",
and save each region's file under the same name.

Airports are keyed by the FAA location id CATS publishes, which equals the IATA code for most
commercial airports; ``airport_agent.analytics.revenue`` resolves the exceptions.
Sponsors self-report and may amend a filing; the reports page says FAA does not guarantee the
data's accuracy or completeness.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path

import duckdb

from airport_agent.data.sources import SourceInfo

PAGE_URL = "https://cats.airports.faa.gov/reports"
FILE_PATTERN = "form127_fy*_*.csv"
TABLE = "cats_financials"

# Our column -> the CATS export's column header.
MONEY_COLUMNS = {
    "operating_revenue_usd": "Total Operating Revenue",
    "aeronautical_revenue_usd": "Total Aeronautical Revenue",
    "non_aeronautical_revenue_usd": "Total Non-Aeronautical Revenue",
    "passenger_airline_revenue_usd": "Total Passenger Airline Aeronautical Revenue",
    "operating_expenses_usd": "Total Operating Expenses",
    # Before depreciation: the cash operating cost, the basis for a payback on new capex.
    "operating_expenses_before_depreciation_usd": "Subtotal - Operating Expenses",
}
COLUMNS = (
    "airport",
    "name",
    "state",
    "hub_size",
    "fiscal_year",
    "fiscal_year_end",
    "date_filed",
    *MONEY_COLUMNS,
    "enplanements",
    "revenue_per_enplanement",
    "airline_cost_per_enplanement",
)

Row = tuple[object, ...]


def _amount(text: str) -> float | None:
    """CATS cell to a number: "$1,234" -> 1234, "($5)" -> -5, "-" or "" -> None."""
    cleaned = text.strip()
    if cleaned in ("", "-"):
        return None
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    digits = re.sub(r"[$,()\s]", "", cleaned)
    value = float(digits)
    return -value if negative else value


def _whole(text: str) -> int | None:
    value = _amount(text)
    return None if value is None else round(value)


def _date(text: str) -> date | None:
    """ "06/30/2025" -> a date. A few filings give only the year as their FYE: no date then."""
    cleaned = text.strip()
    if not cleaned or re.fullmatch(r"\d{4}", cleaned):
        return None
    return datetime.strptime(cleaned, "%m/%d/%Y").date()  # noqa: DTZ007


def parse(text: str) -> list[Row]:
    """Rows of one CATS Form 127 CSV export, in ``COLUMNS`` order.

    The export starts with a title line, an "As of" line and a blank line before the header.
    """
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith('"Year",'))
    rows: list[Row] = []
    for record in csv.DictReader(lines[start:]):
        enplanements = _whole(record["Enplanements"])
        money = {ours: _whole(record[theirs]) for ours, theirs in MONEY_COLUMNS.items()}
        revenue = money["operating_revenue_usd"]
        per_enplanement = (
            round(revenue / enplanements, 2) if revenue is not None and enplanements else None
        )
        rows.append(
            (
                record["Location ID"].strip().upper(),
                record["Airport name"].strip(),
                record["State"].strip(),
                record["Hub size"].strip(),
                int(record["Year"]),
                _date(record["FYE"]),
                _date(record["Date filed"]),
                *money.values(),
                enplanements,
                per_enplanement,
                _amount(record["Passenger Airline CPE (line 1.6 / 16.1)"]),
            )
        )
    return rows


def _read(files: Iterable[Path]) -> list[Row]:
    rows: dict[tuple[object, object], Row] = {}
    for path in files:
        for row in parse(path.read_text(encoding="utf-8")):
            key = (row[0], row[4])  # airport, fiscal year
            if key in rows:
                raise ValueError(f"{path.name}: {row[0]} FY{row[4]} appears in two exports")
            rows[key] = row
    return list(rows.values())


def load(con: duckdb.DuckDBPyConnection, raw_dir: Path) -> SourceInfo:
    files = sorted(raw_dir.glob(FILE_PATTERN))
    if not files:
        raise FileNotFoundError(f"no CATS exports matching {FILE_PATTERN} in {raw_dir}")
    rows = _read(files)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {TABLE} (
            airport VARCHAR, name VARCHAR, state VARCHAR, hub_size VARCHAR,
            fiscal_year INTEGER, fiscal_year_end DATE, date_filed DATE,
            operating_revenue_usd BIGINT, aeronautical_revenue_usd BIGINT,
            non_aeronautical_revenue_usd BIGINT, passenger_airline_revenue_usd BIGINT,
            operating_expenses_usd BIGINT, operating_expenses_before_depreciation_usd BIGINT,
            enplanements BIGINT,
            revenue_per_enplanement DOUBLE, airline_cost_per_enplanement DOUBLE
        )
        """
    )
    con.executemany(f"INSERT INTO {TABLE} VALUES ({', '.join('?' * len(COLUMNS))})", rows)
    years = sorted({int(str(row[4])) for row in rows})
    filed = [d for d in (row[6] for row in rows) if isinstance(d, date)]
    span = f"FY{years[0]}" if len(years) == 1 else f"FY{years[0]} to FY{years[-1]}"
    return SourceInfo(
        table=TABLE,
        title="CATS Form 127: Operating and Financial Summary (Individual Airports)",
        url=PAGE_URL,
        kind="file",
        coverage=f"{span} (annual, sponsor fiscal years; {len(rows)} airport filings)",
        publisher="Federal Aviation Administration",
        updated=max(filed).isoformat() if filed else None,
    )
