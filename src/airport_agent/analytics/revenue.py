"""Airport operating revenue per enplanement, from the sponsors' FAA Form 127 filings (CATS).

The figure is the whole airport's operating revenue (aeronautical and non-aeronautical) for one
sponsor fiscal year divided by the enplanements reported in the same filing. It is placed as a
percentile among the scoring universe (US airports with at least 100,000 T12M passengers) that
have a filing for that year. It describes the past and the whole airport: it is not a terminal's
revenue, a forecast, or a payback estimate.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Literal

from pydantic import BaseModel

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.data.sources.cats import PAGE_URL, TABLE

CAVEATS = [
    "Whole-airport average: all operating revenue (aeronautical and non-aeronautical, every "
    "terminal, parking, rental cars, cargo and GA) divided by all enplanements; not "
    "terminal-specific.",
    "Historical: one sponsor fiscal year as filed; not a forecast, a project revenue estimate "
    "or a payback period.",
    "Self-reported by airport sponsors on FAA Form 5100-127; fiscal years end on different "
    "dates, and a filing may be amended later.",
    "The percentile compares only universe airports with a filing for the same fiscal year.",
]
SOURCE = f"FAA CATS Form 5100-127, Operating and Financial Summary ({PAGE_URL})"


class Financials(BaseModel):
    """One airport's Form 127 filing for one fiscal year."""

    faa_loc_id: str
    name: str
    fiscal_year: int
    fiscal_year_end: date | None
    operating_revenue_usd: int | None
    aeronautical_revenue_usd: int | None
    non_aeronautical_revenue_usd: int | None
    enplanements: int | None
    revenue_per_enplanement: float | None


class AirportRevenue(BaseModel):
    airport: str
    name: str | None
    in_universe: bool
    faa_loc_id: str | None
    fiscal_year: int | None
    fiscal_year_end: date | None
    operating_revenue_usd: int | None
    aeronautical_revenue_usd: int | None
    non_aeronautical_revenue_usd: int | None
    enplanements: int | None
    revenue_per_enplanement: float | None
    percentile: float | None  # among universe airports with a value, 0..1, ties count half
    note: str | None


class RevenueComparison(BaseModel):
    measure: str = "operating revenue per enplanement (USD), sponsor fiscal year"
    fiscal_year: int
    airports: list[AirportRevenue]
    universe_size: int
    universe_with_data: int
    coverage: float  # universe_with_data / universe_size
    whole_airport_average: Literal[True] = True
    terminal_specific: Literal[False] = False
    forecast_or_payback: Literal[False] = False
    caveats: list[str] = CAVEATS
    source: str = SOURCE


def faa_loc_id(iata: str, icao: str | None) -> str:
    """FAA location id for an airport: its ICAO code without the "K" in the contiguous US.

    Usually equal to the IATA code, but not always (AZA is IWA, HHH is HXD). Outside the
    contiguous US the ICAO prefix is two letters and the IATA code is used as is.
    """
    if icao and len(icao) == 4 and icao.startswith("K") and icao[1:].isalnum():
        return icao[1:]
    return iata


def financials_by_airport(
    store: Store, fiscal_year: int | None = None
) -> tuple[int, dict[str, Financials]]:
    """One fiscal year's filings (default: the latest) keyed by the IATA code used elsewhere.

    A filing whose location id matches no airport's IATA/ICAO pair keeps its location id as key.
    """
    year = fiscal_year or int(store.scalar(f"SELECT max(fiscal_year) FROM {TABLE}"))
    filings = {
        r["airport"]: Financials(
            faa_loc_id=r["airport"],
            name=r["name"],
            fiscal_year=r["fiscal_year"],
            fiscal_year_end=r["fiscal_year_end"],
            operating_revenue_usd=r["operating_revenue_usd"],
            aeronautical_revenue_usd=r["aeronautical_revenue_usd"],
            non_aeronautical_revenue_usd=r["non_aeronautical_revenue_usd"],
            enplanements=r["enplanements"],
            revenue_per_enplanement=r["revenue_per_enplanement"],
        )
        for r in store.query(f"SELECT * FROM {TABLE} WHERE fiscal_year = ?", [year])
    }
    by_iata: dict[str, Financials] = {}
    iata_codes: set[str] = set()
    for r in store.query("SELECT airport, icao FROM airports"):
        iata_codes.add(r["airport"])
        filing = filings.get(faa_loc_id(r["airport"], r["icao"]))
        if filing is not None:
            by_iata[r["airport"]] = filing
    claimed = {f.faa_loc_id for f in by_iata.values()}
    for loc_id, filing in filings.items():
        # A location id that is another airport's IATA code must not be read as that airport.
        if loc_id not in claimed and loc_id not in iata_codes:
            by_iata[loc_id] = filing
    return year, by_iata


def _percentile(peers: list[float], value: float | None) -> float | None:
    # Same rule as KpiTable.percentile, which reads only AirportKpis attributes.
    if value is None or not peers:
        return None
    below = sum(1 for v in peers if v < value)
    equal = sum(1 for v in peers if v == value)
    return round((below + 0.5 * equal) / len(peers), 4)


def compare_revenue(
    airports: list[str],
    table: KpiTable,
    financials: Mapping[str, Financials],
    fiscal_year: int,
) -> RevenueComparison:
    """Revenue per enplanement for each airport, with its percentile in the scoring universe."""
    universe = {k.airport for k in table.universe}
    peers = [
        f.revenue_per_enplanement
        for code in universe
        if (f := financials.get(code)) is not None and f.revenue_per_enplanement is not None
    ]
    results = []
    for raw in airports:
        code = raw.strip().upper()
        kpis = table.get(code)
        filing = financials.get(code)
        value = filing.revenue_per_enplanement if filing else None
        if filing is None:
            note = f"no FY{fiscal_year} Form 127 filing in CATS for this airport"
        elif value is None:
            note = "filing has no enplanements, so no per-enplanement figure"
        elif code not in universe:
            note = "outside the 100,000-passenger universe; percentile is against that universe"
        else:
            note = None
        results.append(
            AirportRevenue(
                airport=code,
                name=kpis.name if kpis else (filing.name if filing else None),
                in_universe=code in universe,
                faa_loc_id=filing.faa_loc_id if filing else None,
                fiscal_year=filing.fiscal_year if filing else None,
                fiscal_year_end=filing.fiscal_year_end if filing else None,
                operating_revenue_usd=filing.operating_revenue_usd if filing else None,
                aeronautical_revenue_usd=filing.aeronautical_revenue_usd if filing else None,
                non_aeronautical_revenue_usd=(
                    filing.non_aeronautical_revenue_usd if filing else None
                ),
                enplanements=filing.enplanements if filing else None,
                revenue_per_enplanement=value,
                percentile=_percentile(peers, value),
                note=note,
            )
        )
    return RevenueComparison(
        fiscal_year=fiscal_year,
        airports=results,
        universe_size=len(universe),
        universe_with_data=len(peers),
        coverage=round(len(peers) / len(universe), 4) if universe else 0.0,
    )
