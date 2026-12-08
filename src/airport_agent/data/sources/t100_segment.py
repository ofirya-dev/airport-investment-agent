"""BTS T-100 Segment (All Carriers): departures performed per route, a supplementary table.

Source: https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FMG (TranStats, "Download" form; no
API). It is the union of the domestic and international segment tables, all US and foreign
carriers, all service classes, so using it alone cannot count a flight twice. Each month is
reduced to one row per origin, destination, service class and domestic/international flag,
departures from US airports only (the population of the airport-level T-100 table). Records are
keyed by carrier, entity, route, aircraft type and configuration, class and data source; exact
repeats are dropped and conflicting repeats fail the load.
"""

from __future__ import annotations

import re
import zipfile
from datetime import date

import duckdb

from airport_agent.data.http import Fetcher
from airport_agent.data.sources import SourceInfo

TABLE = "t100_segment_month"
FORM_URL = (
    "https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ=FMG&QO_fu146_anzr=Nv4%20Pn44vr45"
)
PAGE_URL = "https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FMG"
KEY = [
    *("UNIQUE_CARRIER", "UNIQUE_CARRIER_ENTITY", "ORIGIN", "DEST", "AIRCRAFT_TYPE"),
    *("AIRCRAFT_CONFIG", "CLASS", "DATA_SOURCE", "YEAR", "MONTH"),
]
FIELDS = [*KEY, "ORIGIN_COUNTRY", "DISTANCE", "DEPARTURES_PERFORMED"]


def _months(last: date) -> list[date]:
    index = last.year * 12 + last.month - 1
    return [date((index - i) // 12, (index - i) % 12 + 1, 1) for i in range(11, -1, -1)]


def load(con: duckdb.DuckDBPyConnection, fetcher: Fetcher, *, last_month: date) -> SourceInfo:
    """The twelve months ending at ``last_month`` (the T-100 airport table's latest month)."""
    page = fetcher.download(FORM_URL, suffix=".html", use_cache=False).read_text(errors="replace")
    state = dict(re.findall(r'name="(__[A-Z]+)" id="__[A-Z]+" value="([^"]*)"', page))
    con.execute(
        f"CREATE OR REPLACE TEMP TABLE raw_segments ({', '.join(f'{f} VARCHAR' for f in FIELDS)})"
    )
    for month in _months(last_month):
        form = {**state, "cboGeography": "All", "cboYear": str(month.year)}
        form |= {"cboPeriod": str(month.month), "btnDownload": "Download"} | dict.fromkeys(
            FIELDS, "on"
        )
        archive = fetcher.download(FORM_URL, suffix=".zip", form=form)
        if not zipfile.is_zipfile(archive):
            archive.unlink()
            raise ValueError(f"TranStats returned no zip for {month:%Y-%m}")
        with zipfile.ZipFile(archive) as bundle:
            member = next(n for n in bundle.namelist() if n.lower().endswith(".csv"))
            extracted = bundle.extract(member, archive.parent / f"{archive.stem}_csv")
        con.execute(
            f"INSERT INTO raw_segments SELECT {', '.join(FIELDS)} "
            "FROM read_csv(?, header = true, all_varchar = true)",
            [extracted],
        )
    unique = con.execute(f"SELECT count(DISTINCT ({', '.join(KEY)})) FROM raw_segments").fetchone()
    distinct = con.execute("SELECT count(*) FROM (SELECT DISTINCT * FROM raw_segments)").fetchone()
    if unique != distinct:
        raise ValueError("T-100 segment records conflict: one key with different values")
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {TABLE} AS
        SELECT ORIGIN AS origin, DEST AS dest,
               make_date(YEAR::INTEGER, MONTH::INTEGER, 1) AS month,
               -- Missing, or zero between two different airports: unknown, not zero miles.
               CASE WHEN TRY_CAST(DISTANCE AS DOUBLE) > 0 OR ORIGIN = DEST
                    THEN TRY_CAST(DISTANCE AS DOUBLE) END AS distance_mi,
               DATA_SOURCE LIKE 'D%' AS domestic,
               CLASS AS service_class,
               sum(TRY_CAST(DEPARTURES_PERFORMED AS DOUBLE))::BIGINT AS departures
        FROM (SELECT DISTINCT * FROM raw_segments)
        WHERE ORIGIN_COUNTRY = 'US'
        GROUP BY ALL HAVING sum(TRY_CAST(DEPARTURES_PERFORMED AS DOUBLE)) > 0
        ORDER BY origin, dest, month, service_class, domestic
        """
    )
    first, last, months = con.execute(
        f"SELECT strftime(min(month), '%Y-%m'), strftime(max(month), '%Y-%m'), "
        f"count(DISTINCT month) FROM {TABLE}"
    ).fetchone() or (None, None, 0)
    return SourceInfo(
        table=TABLE,
        title="T-100 Segment (All Carriers)",
        url=PAGE_URL,
        kind="file",
        coverage=(
            f"{first} to {last} ({months} of 12 months; departures performed from US airports, "
            "all carriers, by route, service class and domestic/international)"
        ),
        publisher="U.S. DOT/Bureau of Transportation Statistics",
        updated=date.today().isoformat(),  # noqa: DTZ011 - access date; TranStats gives none
        supplementary=True,
    )
