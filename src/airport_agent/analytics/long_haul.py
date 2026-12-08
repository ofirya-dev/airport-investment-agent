"""Share of long-haul departures from an airport.

Long-haul has no single industry definition; the threshold is a parameter (default 3,000 statute
miles, roughly a six-hour flight). Two sources are combined and reported separately, because
neither covers everything:
- On-Time: exact distance for every domestic flight of the reporting passenger carriers.
- T-100: all carriers including cargo, but only the average distance of international departures.
When the supplementary route table (T-100 Segment, all carriers) covers the airport and the same
twelve months, the all-departures share is counted route by route instead (method "direct");
otherwise it falls back to the estimate below (method "estimate (fallback)"), and says so.
"""

from __future__ import annotations

from collections.abc import Callable

import duckdb
from pydantic import BaseModel

from airport_agent.analytics.kpis import AirportKpis, KpiTable

DEFAULT_THRESHOLD_MI = 3000
# The other common definition: 4,000 km (Eurocontrol's long-haul boundary), in statute miles.
ALTERNATIVE_THRESHOLD_MI = 2485
SEGMENTS = "t100_segment_month"
DIRECT = "direct (T-100 segments)"
FALLBACK = "estimate (fallback)"
# T-100 service classes: F scheduled and L non-scheduled passenger/cargo; G and P all-cargo.
POPULATIONS: dict[str, Callable[[str, bool], bool]] = {
    "all departures": lambda cls, dom: True,
    "passenger service (classes F, L)": lambda cls, dom: cls in ("F", "L"),
    "cargo service (classes G, P)": lambda cls, dom: cls in ("G", "P"),
    "domestic": lambda cls, dom: dom,
    "international": lambda cls, dom: not dom,
}


class Route(BaseModel):
    dest: str
    distance_mi: float
    flights: int


class ThresholdShare(BaseModel):
    """The two headline shares at one threshold, so the definition is visible in the answer."""

    threshold_mi: int
    passenger_flights_share: float | None  # domestic, reporting passenger carriers, exact
    all_departures_share: float | None  # all carriers incl. cargo; see method
    method: str = FALLBACK
    passenger_service_share: float | None = None  # all carriers, classes F and L; direct only


class Population(BaseModel):
    """Departures performed from the airport in one population, counted route by route."""

    population: str
    departures: int
    long_haul_departures: int
    unknown_distance_departures: int  # left out of the share
    share: float | None
    airport_level_departures: int | None = None  # T-100 airport table, where definitions match


class LongHaulShare(BaseModel):
    airport: str
    threshold_mi: int
    domestic_flights: int
    domestic_long_haul_flights: int
    domestic_long_haul_share: float | None
    top_long_routes: list[Route]
    all_carrier_departures: int
    international_departures: int
    international_avg_distance_mi: float | None
    international_counted_as_long_haul: bool
    combined_estimate_share: float | None
    passengers_per_departure: float | None
    period: str
    assumptions: list[str]
    caveats: list[str]
    # The answer depends on the definition: both shares at the requested threshold and at the
    # other common one (3,000 mi and 4,000 km).
    by_definition: list[ThresholdShare] = []
    # The all-departures share at threshold_mi: counted from route records when method is direct,
    # otherwise the estimate above (combined_estimate_share).
    method: str = FALLBACK
    all_departures_share: float | None = None
    passenger_service_share: float | None = None
    populations: list[Population] = []  # direct only
    route_source: str | None = None  # direct only: dataset, period and coverage
    fallback_reason: str | None = None


Cells = list[tuple[str, bool, float | None, int]]  # service class, domestic, distance, departures


RECONCILE_TOLERANCE = 0.02  # route-level vs airport-level departures


def _segment_cells(table: KpiTable, kpis: AirportKpis) -> tuple[Cells | None, str | None]:
    """Route-level departures for the airport over the T-100 window, or why there are none."""
    store = table.store
    if SEGMENTS not in getattr(store, "tables", set()):
        return None, "the route-level T-100 table is not in the snapshot"
    window = "month > ?::DATE - INTERVAL 12 MONTH AND month <= ?::DATE"
    try:
        months = store.scalar(
            f"SELECT count(DISTINCT month) FROM {SEGMENTS} WHERE {window}", [table.t100_month] * 2
        )
        rows = store.query(
            f"SELECT service_class, domestic, distance_mi, sum(departures) AS deps FROM {SEGMENTS}"
            f" WHERE origin = ? AND {window} GROUP BY ALL",
            [kpis.airport, table.t100_month, table.t100_month],
        )
    except duckdb.Error as exc:
        return None, f"the route-level T-100 table could not be read ({type(exc).__name__})"
    if months != 12:
        return None, f"the route-level T-100 table covers {months} of the 12 months"
    if not rows and kpis.departures_t12m:
        return None, f"the route-level T-100 table has no records for {kpis.airport}"
    # A code change or a partial period shows up as a gap against the airport-level table.
    route_total = sum(int(r["deps"]) for r in rows)
    if kpis.departures_t12m and abs(route_total / kpis.departures_t12m - 1) > RECONCILE_TOLERANCE:
        return None, (
            f"route records cover {route_total:,} of {kpis.departures_t12m:,} departures in the "
            "airport-level table (an airport code change or a partial period)"
        )
    return [
        (r["service_class"], r["domestic"], r["distance_mi"], int(r["deps"])) for r in rows
    ], None


def _populations(cells: Cells, threshold_mi: int) -> list[Population]:
    out = []
    for name, keep in POPULATIONS.items():
        mine = [(d, n) for cls, dom, d, n in cells if keep(cls, dom)]
        deps = sum(n for _, n in mine)
        unknown = sum(n for d, n in mine if d is None)
        long = sum(n for d, n in mine if d is not None and d >= threshold_mi)
        share = long / (deps - unknown) if deps - unknown else None
        out.append(
            Population(
                population=name,
                departures=deps,
                long_haul_departures=long,
                unknown_distance_departures=unknown,
                share=share,
            )
        )
    return out


def long_haul_share(
    airport: str,
    table: KpiTable,
    threshold_mi: int = DEFAULT_THRESHOLD_MI,
    _compare: bool = True,
) -> LongHaulShare | None:
    kpis = table.get(airport)
    if kpis is None:
        return None
    store = table.store
    window = [table.ontime_month]
    dom = store.query(
        """
        SELECT coalesce(sum(flights), 0) AS flights,
               coalesce(sum(flights) FILTER (WHERE distance_mi >= ?), 0) AS long_flights
        FROM ontime_route_month
        WHERE origin = ? AND month > ?::DATE - INTERVAL 12 MONTH
        """,
        [threshold_mi, kpis.airport, *window],
    )[0]
    routes = store.query(
        """
        SELECT dest, avg(distance_mi) AS distance_mi, sum(flights) AS flights
        FROM ontime_route_month
        WHERE origin = ? AND month > ?::DATE - INTERVAL 12 MONTH
        GROUP BY dest ORDER BY distance_mi DESC LIMIT 5
        """,
        [kpis.airport, *window],
    )
    intl = store.query(
        """
        SELECT sum(intl_departures) AS deps,
               sum(intl_avg_distance_mi * intl_departures) FILTER (WHERE intl_avg_distance_mi > 0)
                   / nullif(sum(intl_departures) FILTER (WHERE intl_avg_distance_mi > 0), 0) AS dist
        FROM t100_airport_month
        WHERE airport = ? AND month > ?::DATE - INTERVAL 12 MONTH
        """,
        [kpis.airport, table.t100_month],
    )[0]
    intl_deps = int(intl["deps"] or 0)
    intl_dist = intl["dist"]
    intl_long = intl_dist is not None and intl_dist >= threshold_mi
    domestic_flights, domestic_long = int(dom["flights"]), int(dom["long_flights"])
    dom_share = domestic_long / domestic_flights if domestic_flights else None
    # Combined estimate over all-carrier departures: domestic long-haul share applied to domestic
    # departures, plus international departures only when their average distance qualifies.
    domestic_deps = kpis.departures_t12m - intl_deps
    combined = None
    if kpis.departures_t12m and dom_share is not None:
        long_deps = dom_share * domestic_deps + (intl_deps if intl_long else 0)
        combined = long_deps / kpis.departures_t12m
    cells, reason = _segment_cells(table, kpis)
    populations = _populations(cells, threshold_mi) if cells is not None else []
    # Reconciliation: the airport-level table splits only domestic and international.
    airport_level = (kpis.departures_t12m, None, None, domestic_deps, intl_deps)
    for pop, level in zip(populations, airport_level if populations else (), strict=True):
        pop.airport_level_departures = level
    direct = {p.population: p.share for p in populations}
    all_share = direct["all departures"] if cells is not None else combined
    pax_share = direct.get("passenger service (classes F, L)")
    method = DIRECT if cells is not None else FALLBACK
    by_definition = [
        ThresholdShare(
            threshold_mi=threshold_mi,
            passenger_flights_share=dom_share,
            all_departures_share=all_share,
            method=method,
            passenger_service_share=pax_share,
        )
    ]
    if _compare:
        for other in (DEFAULT_THRESHOLD_MI, ALTERNATIVE_THRESHOLD_MI):
            if other != threshold_mi:
                alt = long_haul_share(airport, table, other, _compare=False)
                if alt is not None:
                    by_definition.append(
                        ThresholdShare(
                            threshold_mi=other,
                            passenger_flights_share=alt.domestic_long_haul_share,
                            all_departures_share=alt.all_departures_share,
                            method=alt.method,
                            passenger_service_share=alt.passenger_service_share,
                        )
                    )
    source = table.store.source(SEGMENTS) if cells is not None else {}
    if cells is not None:
        diffs = [
            f"{p.population} {p.departures - p.airport_level_departures:+,}"
            for p in populations
            if p.airport_level_departures is not None
        ]
        notes = [
            "All-departures share counted route by route from T-100 Segment (All Carriers): "
            "departures performed on segments of at least the threshold over all departures "
            "performed, all US and foreign carriers, domestic and international, every service "
            "class. Passenger service means classes F and L; cargo service G and P.",
            "combined_estimate_share is the earlier estimate, kept only for comparison; the "
            "direct count supersedes it.",
            "Route-level minus airport-level T-100 departures: " + "; ".join(diffs) + ".",
        ]
    else:
        notes = [f"No direct count: {reason}; the all-departures share is the estimate."]
    return LongHaulShare(
        by_definition=sorted(by_definition, key=lambda t: -t.threshold_mi),
        method=method,
        all_departures_share=all_share,
        passenger_service_share=pax_share,
        populations=populations,
        route_source=f"{source['title']}, {source['coverage']}" if source else None,
        fallback_reason=reason,
        airport=kpis.airport,
        threshold_mi=threshold_mi,
        domestic_flights=domestic_flights,
        domestic_long_haul_flights=domestic_long,
        domestic_long_haul_share=dom_share,
        top_long_routes=[
            Route(dest=r["dest"], distance_mi=r["distance_mi"], flights=r["flights"])
            for r in routes
        ],
        all_carrier_departures=kpis.departures_t12m,
        international_departures=intl_deps,
        international_avg_distance_mi=intl_dist,
        international_counted_as_long_haul=intl_long,
        combined_estimate_share=combined,
        passengers_per_departure=kpis.passengers_per_departure,
        period=f"On-Time {table.ontime_label}; T-100 {table.t12m_label}",
        assumptions=[
            f"Long-haul means a stage length of at least {threshold_mi:,} statute miles.",
            *(
                []
                if cells is not None
                else [
                    "Estimate: international departures count as long-haul only if their "
                    "average distance does, and the domestic long-haul share of reporting "
                    "passenger carriers is applied to all domestic departures, cargo included.",
                ]
            ),
        ],
        caveats=[
            "The domestic share is exact for reporting passenger carriers; smaller and cargo "
            "carriers are not in On-Time.",
            *(
                [
                    "Passenger service (T-100) also counts regional and commuter carriers that "
                    "On-Time does not cover, and the two use windows one month apart, so its "
                    "share can differ from the domestic passenger-flight share."
                ]
                if cells is not None
                else ["The all-departures figure is an estimate built from an average distance."]
            ),
            "T-100 departures include all-cargo flights; a low passengers-per-departure figure "
            "means many departures are freighters.",
            *notes,
        ],
    )
