"""Per-airport KPIs over a trailing twelve months (T12M), computed in SQL from the snapshot.

T12M windows cancel out seasonality. Each KPI is also placed as a percentile within a reference
universe of US commercial airports, so a value reads as "higher than X% of comparable airports"
and comparisons work even between just two airports.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from datetime import date

from pydantic import BaseModel

from airport_agent.analytics.store import Store

UNIVERSE_MIN_PASSENGERS = 100_000  # T12M enplanements; below this, terminal investment is moot


class AirportKpis(BaseModel):
    airport: str
    name: str
    city: str | None
    state: str | None
    hub_class: str | None
    # Demand and capacity (BTS T-100, all carriers including cargo)
    passengers_t12m: int
    passengers_prior_t12m: int | None
    passengers_2019: int | None
    growth_yoy: float | None
    vs_2019: float | None
    seats_t12m: int
    load_factor: float | None
    departures_t12m: int
    seats_per_departure: float | None
    passengers_per_departure: float | None
    intl_departure_share: float | None
    avg_distance_mi: float | None
    # Airfield (OurAirports runways)
    runways: int | None
    departures_per_runway: float | None
    # Operations (BTS On-Time, domestic flights of reporting carriers)
    ontime_flights_t12m: int | None
    taxi_out_min: float | None
    dep_delay_min: float | None
    delayed_15_share: float | None
    cancelled_share: float | None
    # Pricing (DOT airfare, last four quarters)
    fare_premium: float | None
    fare_markets: int | None


class KpiTable:
    """KPIs for every US airport with T-100 traffic, plus percentile lookups."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.t100_month = store.latest_month("t100_airport_month")
        self.ontime_month = store.latest_month("ontime_route_month")
        self.rows = {k.airport: k for k in _compute(store, self.t100_month, self.ontime_month)}
        self.universe = [
            k for k in self.rows.values() if k.passengers_t12m >= UNIVERSE_MIN_PASSENGERS
        ]

    def get(self, airport: str) -> AirportKpis | None:
        return self.rows.get(airport.upper())

    def percentile(self, metric: str, value: float | None) -> float | None:
        """Share of the reference universe below ``value`` (ties count half), 0..1."""
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return None
        peers = [v for v in (getattr(k, metric) for k in self.universe) if v is not None]
        if not peers:
            return None
        below = sum(1 for v in peers if v < value)
        equal = sum(1 for v in peers if v == value)
        return (below + 0.5 * equal) / len(peers)

    @property
    def t12m_label(self) -> str:
        return f"{_months_back(self.t100_month, 11):%Y-%m} to {self.t100_month:%Y-%m}"

    @property
    def ontime_label(self) -> str:
        return f"{_months_back(self.ontime_month, 11):%Y-%m} to {self.ontime_month:%Y-%m}"


def _months_back(month: date, n: int) -> date:
    index = month.year * 12 + month.month - 1 - n
    return date(index // 12, index % 12 + 1, 1)


def _ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or not denominator:
        return None
    return numerator / denominator


def _compute(store: Store, t100_month: date, ontime_month: date) -> Iterable[AirportKpis]:
    rows = store.query(
        """
        WITH t100 AS (
            SELECT
                airport,
                sum(passengers) FILTER (WHERE month > ?::DATE - INTERVAL 12 MONTH) AS pax,
                sum(passengers) FILTER (WHERE month <= ?::DATE - INTERVAL 12 MONTH
                                          AND month > ?::DATE - INTERVAL 24 MONTH) AS pax_prior,
                count(*) FILTER (WHERE month <= ?::DATE - INTERVAL 12 MONTH
                                   AND month > ?::DATE - INTERVAL 24 MONTH) AS prior_months,
                sum(passengers) FILTER (WHERE year(month) = 2019) AS pax_2019,
                sum(seats) FILTER (WHERE month > ?::DATE - INTERVAL 12 MONTH) AS seats,
                sum(departures) FILTER (WHERE month > ?::DATE - INTERVAL 12 MONTH) AS deps,
                sum(intl_departures) FILTER (WHERE month > ?::DATE - INTERVAL 12 MONTH) AS intl,
                -- Months with no recorded distance (NULL, or 0 in snapshots built before it was
                -- kept NULL) are left out of both sides of the average.
                sum(avg_distance_mi * departures) FILTER (WHERE month > ?::DATE - INTERVAL 12 MONTH
                                                          AND avg_distance_mi > 0)
                    AS distance_x_deps,
                sum(departures) FILTER (WHERE month > ?::DATE - INTERVAL 12 MONTH
                                          AND avg_distance_mi > 0) AS deps_with_distance
            FROM t100_airport_month
            GROUP BY airport
        ),
        rwy AS (
            SELECT airport, count(*) FILTER (WHERE hard_surface) AS hard, count(*) AS total
            FROM runways GROUP BY airport
        ),
        ot AS (
            SELECT
                origin AS airport,
                sum(flights) AS flights,
                sum(cancelled) AS cancelled,
                sum(taxi_out_min_sum) / nullif(sum(taxi_out_n), 0) AS taxi_out,
                sum(dep_delay_min_sum) / nullif(sum(dep_delay_n), 0) AS dep_delay,
                sum(dep_delayed_15) / nullif(sum(dep_delay_n), 0) AS delayed_15
            FROM ontime_route_month
            WHERE month > ?::DATE - INTERVAL 12 MONTH
            GROUP BY origin
        ),
        curve AS (  -- national fare-vs-distance curve: ln(fare) = a + b * ln(distance)
            SELECT regr_intercept(ln(avg_fare_usd), ln(distance_mi)) AS a,
                   regr_slope(ln(avg_fare_usd), ln(distance_mi)) AS b
            FROM airfare_market WHERE avg_fare_usd > 0 AND distance_mi > 0
        ),
        market_ends AS (
            SELECT airport_1 AS airport, * EXCLUDE (airport_1, airport_2) FROM airfare_market
            UNION ALL
            SELECT airport_2 AS airport, * EXCLUDE (airport_1, airport_2) FROM airfare_market
        ),
        fares AS (
            SELECT
                m.airport,
                sum(m.passengers_per_day * m.avg_fare_usd / exp(c.a + c.b * ln(m.distance_mi)))
                    / sum(m.passengers_per_day) - 1 AS premium,
                count(*) AS markets
            FROM market_ends m, curve c
            WHERE m.avg_fare_usd > 0 AND m.distance_mi > 0
            GROUP BY m.airport
        )
        SELECT
            t.*, a.name, a.city, a.state, b.hub_class,
            coalesce(nullif(r.hard, 0), r.total) AS runways,
            ot.flights AS ot_flights, ot.cancelled AS ot_cancelled,
            ot.taxi_out, ot.dep_delay, ot.delayed_15,
            f.premium, f.markets
        FROM t100 t
        JOIN airports a USING (airport)
        LEFT JOIN faa_boardings b USING (airport)
        LEFT JOIN rwy r USING (airport)
        LEFT JOIN ot USING (airport)
        LEFT JOIN fares f USING (airport)
        WHERE t.pax > 0
        """,
        [t100_month] * 10 + [ontime_month],
    )
    for r in rows:
        pax, seats, deps = int(r["pax"]), int(r["seats"] or 0), int(r["deps"] or 0)
        prior = int(r["pax_prior"]) if r["pax_prior"] and r["prior_months"] == 12 else None
        pax_2019 = int(r["pax_2019"]) if r["pax_2019"] else None
        growth = _ratio(pax, prior)
        recovery = _ratio(pax, pax_2019)
        yield AirportKpis(
            airport=r["airport"],
            name=r["name"],
            city=r["city"],
            state=r["state"],
            hub_class=r["hub_class"],
            passengers_t12m=pax,
            passengers_prior_t12m=prior,
            passengers_2019=pax_2019,
            growth_yoy=growth - 1 if growth is not None else None,
            vs_2019=recovery - 1 if recovery is not None else None,
            seats_t12m=seats,
            load_factor=_ratio(pax, seats),
            departures_t12m=deps,
            seats_per_departure=_ratio(seats, deps),
            passengers_per_departure=_ratio(pax, deps),
            intl_departure_share=_ratio(r["intl"], deps),
            avg_distance_mi=_ratio(r["distance_x_deps"], r["deps_with_distance"]),
            runways=r["runways"],
            departures_per_runway=_ratio(deps, r["runways"]),
            ontime_flights_t12m=r["ot_flights"],
            taxi_out_min=r["taxi_out"],
            dep_delay_min=r["dep_delay"],
            delayed_15_share=r["delayed_15"],
            cancelled_share=_ratio(r["ot_cancelled"], r["ot_flights"]),
            fare_premium=r["premium"],
            fare_markets=r["markets"],
        )
