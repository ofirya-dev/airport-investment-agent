"""Share of long-haul departures from an airport.

Long-haul has no single industry definition; the threshold is a parameter (default 3,000 statute
miles, roughly a six-hour flight). Two sources are combined and reported separately, because
neither covers everything:
- On-Time: exact distance for every domestic flight of the reporting passenger carriers.
- T-100: all carriers including cargo, but only the average distance of international departures.
"""

from __future__ import annotations

from pydantic import BaseModel

from airport_agent.analytics.kpis import KpiTable

DEFAULT_THRESHOLD_MI = 3000
# The other common definition: 4,000 km (Eurocontrol's long-haul boundary), in statute miles.
ALTERNATIVE_THRESHOLD_MI = 2485


class Route(BaseModel):
    dest: str
    distance_mi: float
    flights: int


class ThresholdShare(BaseModel):
    """The two headline shares at one threshold, so the definition is visible in the answer."""

    threshold_mi: int
    passenger_flights_share: float | None  # domestic, reporting passenger carriers, exact
    all_departures_share: float | None  # all carriers incl. cargo, estimate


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
    by_definition = [
        ThresholdShare(
            threshold_mi=threshold_mi,
            passenger_flights_share=dom_share,
            all_departures_share=combined,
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
                            all_departures_share=alt.combined_estimate_share,
                        )
                    )
    return LongHaulShare(
        by_definition=sorted(by_definition, key=lambda t: -t.threshold_mi),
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
            "International departures count as long-haul only if their average distance does.",
            "In the combined estimate, the domestic long-haul share of reporting passenger "
            "carriers is applied to all domestic departures, cargo flights included.",
        ],
        caveats=[
            "The domestic share is exact for reporting passenger carriers; smaller and cargo "
            "carriers are not in On-Time.",
            "T-100 departures include all-cargo flights; a low passengers-per-departure figure "
            "means many departures are freighters.",
            "The combined figure is an estimate built from an average international distance.",
        ],
    )
