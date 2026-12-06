"""Regions and airport name resolution, so questions can use everyday names.

Regions are the US Census Bureau divisions, a standard and citable grouping. Name resolution is
deliberately simple and transparent: exact codes first, then known abbreviations, then city and
airport-name matches ranked by traffic. Ambiguity is returned to the caller, never hidden.
"""

from __future__ import annotations

from pydantic import BaseModel

from airport_agent.analytics.kpis import KpiTable

# US Census Bureau divisions: https://www2.census.gov/geo/pdfs/maps-data/maps/reference/us_regdiv.pdf
REGIONS: dict[str, list[str]] = {
    "new-england": ["CT", "MA", "ME", "NH", "RI", "VT"],
    "middle-atlantic": ["NJ", "NY", "PA"],
    "east-north-central": ["IL", "IN", "MI", "OH", "WI"],
    "west-north-central": ["IA", "KS", "MN", "MO", "ND", "NE", "SD"],
    "south-atlantic": ["DC", "DE", "FL", "GA", "MD", "NC", "SC", "VA", "WV"],
    "east-south-central": ["AL", "KY", "MS", "TN"],
    "west-south-central": ["AR", "LA", "OK", "TX"],
    "mountain": ["AZ", "CO", "ID", "MT", "NM", "NV", "UT", "WY"],
    "pacific": ["AK", "CA", "HI", "OR", "WA"],
}

# Everyday abbreviations that do not appear in airport or city names.
ALIASES: dict[str, str] = {
    "la": "los angeles",
    "sf": "san francisco",
    "nyc": "new york",
    "dc": "washington",
    "oc": "santa ana",
    "orange county": "santa ana",
    "vegas": "las vegas",
}


class Candidate(BaseModel):
    airport: str
    name: str
    city: str | None
    state: str | None
    passengers_t12m: int


class Resolution(BaseModel):
    query: str
    candidates: list[Candidate]
    ambiguous: bool
    note: str


def region_states(region: str) -> list[str] | None:
    return REGIONS.get(region.strip().lower().replace(" ", "-").replace("_", "-"))


def airports_in_states(states: list[str], table: KpiTable) -> list[str]:
    wanted = {s.upper() for s in states}
    rows = [k for k in table.rows.values() if k.state in wanted]
    return [k.airport for k in sorted(rows, key=lambda k: -k.passengers_t12m)]


def resolve_airport(query: str, table: KpiTable, limit: int = 5) -> Resolution:
    text = query.strip()
    code = table.get(text) if len(text) == 3 else None
    if code is not None:
        return Resolution(
            query=query,
            candidates=[_candidate(code.airport, table)],
            ambiguous=False,
            note="matched an airport code",
        )
    needle = ALIASES.get(text.lower(), text.lower())
    matches = [
        k
        for k in table.rows.values()
        if needle in (k.city or "").lower() or needle in k.name.lower()
    ]
    matches.sort(key=lambda k: -k.passengers_t12m)
    candidates = [_candidate(k.airport, table) for k in matches[:limit]]
    if not candidates:
        note = "no airport matched; try a code or a city name"
    elif len(candidates) == 1:
        note = "single match"
    else:
        note = "several airports match; candidates are ordered by passenger traffic"
    return Resolution(query=query, candidates=candidates, ambiguous=len(candidates) > 1, note=note)


def _candidate(airport: str, table: KpiTable) -> Candidate:
    k = table.rows[airport]
    return Candidate(
        airport=k.airport,
        name=k.name,
        city=k.city,
        state=k.state,
        passengers_t12m=k.passengers_t12m,
    )
