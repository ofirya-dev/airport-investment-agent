"""Unmet demand: a lower-bound estimate of the capacity an airport is short of, with evidence.

Spilled demand (travellers who wanted a seat and did not get one) cannot be observed in public
data. What can be measured is how far traffic runs above a practical load-factor ceiling. For each
month, seats needed to carry that month's passengers at the target load factor are compared with
seats flown; the shortfalls are summed over the trailing twelve months, so peak-season pressure
is not averaged away by quiet months. The result is a floor: real unmet demand also includes
travellers who never appear in the data because there was no seat to book.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from airport_agent.analytics.kpis import KpiTable

DEFAULT_TARGET_LOAD_FACTOR = 0.85


class MonthLoad(BaseModel):
    month: str
    passengers: int
    seats: int
    load_factor: float
    seat_shortfall: int


class Evidence(BaseModel):
    signal: str
    definition: str
    value: float | None
    percentile: float | None
    reading: str


class UnmetDemand(BaseModel):
    airport: str
    name: str
    target_load_factor: float = Field(ge=0.5, le=1.0)
    load_factor_t12m: float | None
    months_above_target: int
    seat_shortfall_t12m: int
    extra_departures_t12m: int | None
    seats_per_departure: float | None
    months: list[MonthLoad]
    evidence: list[Evidence]
    period: str
    assumptions: list[str]
    caveats: list[str]


def _reading(percentile: float | None, high: str, low: str) -> str:
    if percentile is None:
        return "not available"
    if percentile >= 0.75:
        return high
    if percentile <= 0.25:
        return low
    return "within the normal range"


def unmet_demand(
    airport: str, table: KpiTable, target_load_factor: float = DEFAULT_TARGET_LOAD_FACTOR
) -> UnmetDemand | None:
    kpis = table.get(airport)
    if kpis is None:
        return None
    rows = table.store.query(
        """
        SELECT strftime(month, '%Y-%m') AS month, passengers, seats
        FROM t100_airport_month
        WHERE airport = ? AND month > ?::DATE - INTERVAL 12 MONTH AND seats > 0
        ORDER BY month
        """,
        [kpis.airport, table.t100_month],
    )
    months = []
    for r in rows:
        shortfall = max(0, round(r["passengers"] / target_load_factor - r["seats"]))
        months.append(
            MonthLoad(
                month=r["month"],
                passengers=r["passengers"],
                seats=r["seats"],
                load_factor=r["passengers"] / r["seats"],
                seat_shortfall=shortfall,
            )
        )
    shortfall_total = sum(m.seat_shortfall for m in months)
    spd = kpis.seats_per_departure
    evidence = [
        Evidence(
            signal="load_factor",
            definition="share of seats filled, trailing twelve months (T-100)",
            value=kpis.load_factor,
            percentile=table.percentile("load_factor", kpis.load_factor),
            reading=_reading(
                table.percentile("load_factor", kpis.load_factor),
                "planes fuller than at most US airports",
                "planes emptier than at most US airports",
            ),
        ),
        Evidence(
            signal="fare_premium",
            definition="fare relative to the national fare-for-distance curve, minus 1 (DOT)",
            value=kpis.fare_premium,
            percentile=table.percentile("fare_premium", kpis.fare_premium),
            reading=_reading(
                table.percentile("fare_premium", kpis.fare_premium),
                "fares well above the distance norm: consistent with constrained supply",
                "fares below the distance norm: little sign of scarcity",
            ),
        ),
        Evidence(
            signal="taxi_out_min",
            definition="average taxi-out time in minutes, domestic flights (On-Time)",
            value=kpis.taxi_out_min,
            percentile=table.percentile("taxi_out_min", kpis.taxi_out_min),
            reading=_reading(
                table.percentile("taxi_out_min", kpis.taxi_out_min),
                "long runway queues: the airfield limits how many flights can be added",
                "short runway queues: airfield has headroom",
            ),
        ),
        Evidence(
            signal="delayed_15_share",
            definition="share of departures 15 or more minutes late, domestic flights (On-Time)",
            value=kpis.delayed_15_share,
            percentile=table.percentile("delayed_15_share", kpis.delayed_15_share),
            reading=_reading(
                table.percentile("delayed_15_share", kpis.delayed_15_share),
                "frequent delays: schedule is operating close to its limits",
                "few delays",
            ),
        ),
        Evidence(
            signal="growth_yoy",
            definition="passengers in the trailing twelve months vs the twelve before (T-100)",
            value=kpis.growth_yoy,
            percentile=table.percentile("growth_yoy", kpis.growth_yoy),
            reading=_reading(
                table.percentile("growth_yoy", kpis.growth_yoy),
                "demand growing faster than at most airports",
                "demand growing slower than at most airports",
            ),
        ),
    ]
    return UnmetDemand(
        airport=kpis.airport,
        name=kpis.name,
        target_load_factor=target_load_factor,
        load_factor_t12m=kpis.load_factor,
        months_above_target=sum(1 for m in months if m.load_factor > target_load_factor),
        seat_shortfall_t12m=shortfall_total,
        extra_departures_t12m=round(shortfall_total / spd) if spd else None,
        seats_per_departure=spd,
        months=months,
        evidence=evidence,
        period=f"T-100 {table.t12m_label}; On-Time {table.ontime_label}",
        assumptions=[
            f"A load factor of {target_load_factor:.0%} is treated as the practical ceiling; "
            "above it, travellers start being turned away or priced out.",
            "Extra departures use the airport's current average seats per departure.",
        ],
        caveats=[
            "This is a lower bound, not a forecast: demand that never found a seat is invisible.",
            "All-cargo flights carry no seats, so they do not distort the load factor, but they "
            "do inflate departure counts.",
        ],
    )
