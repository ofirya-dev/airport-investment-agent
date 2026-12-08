"""Unmet demand question: a capacity-headroom proxy, with the evidence around it.

Rejected demand (travellers who wanted a seat and did not get one) cannot be observed in public
data, so it is not estimated here. What can be measured is capacity headroom: for each month, the
seats needed to carry that month's passengers at an assumed target load factor are compared with
seats flown, and the positive deficits are summed over the trailing twelve months, so
peak-season pressure is not averaged away by quiet months.

A positive headroom deficit says flights ran fuller than the target; it does not say anyone was
turned away. Every passenger who wanted a seat may have got one. It is neither an estimate nor a
lower bound of rejected demand. ``seat_shortfall_t12m`` and ``extra_departures_t12m`` keep their
names for compatibility; read them as the headroom deficit and the departures that would restore
the target load factor at current seats per departure.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from airport_agent.analytics import gates
from airport_agent.analytics.constraints import COVERAGE_NOTE, summaries
from airport_agent.analytics.kpis import KpiTable

DEFAULT_TARGET_LOAD_FACTOR = 0.85
# The deficit depends heavily on the assumed target, so every answer carries it at these too.
SENSITIVITY_TARGETS = (0.80, 0.85, 0.90)


class MonthLoad(BaseModel):
    month: str
    passengers: int
    seats: int
    load_factor: float
    seat_shortfall: int


class TargetSensitivity(BaseModel):
    """The headroom deficit at one assumed target load factor."""

    target_load_factor: float
    months_above_target: int
    seat_shortfall_t12m: int
    extra_departures_t12m: int | None


class Evidence(BaseModel):
    signal: str
    definition: str
    value: float | None
    percentile: float | None
    reading: str


MEASURE = (
    "capacity headroom deficit: seats needed to carry observed passengers at the target load "
    "factor, minus seats flown, summed over months above the target; not rejected demand"
)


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
    months_covered: int = 12  # months with seat data in the window; missing months are unknown
    measure: str = MEASURE
    evidence: list[Evidence]
    period: str
    assumptions: list[str]
    caveats: list[str]
    binding_constraints: list[str] = []  # sourced legal or regulatory limits (constraints.py)
    constraints_note: str = COVERAGE_NOTE
    gate_evidence: str | None = None  # sourced gate count (gates.py); None = not checked
    gates_note: str = gates.COVERAGE_NOTE
    # The same deficit at other targets: the figure is a range, not one number.
    target_sensitivity: list[TargetSensitivity] = []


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
    sensitivity = []
    for target in sorted({*SENSITIVITY_TARGETS, target_load_factor}):
        deficit = sum(max(0, round(m.passengers / target - m.seats)) for m in months)
        sensitivity.append(
            TargetSensitivity(
                target_load_factor=target,
                months_above_target=sum(1 for m in months if m.load_factor > target),
                seat_shortfall_t12m=deficit,
                extra_departures_t12m=round(deficit / spd) if spd else None,
            )
        )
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
                "long taxi-out times: a possible airfield constraint, "
                "not proof of runway saturation",
                "short taxi-out times: no sign of an airfield constraint in this measure",
            ),
        ),
        Evidence(
            signal="delayed_15_share",
            definition="share of departures 15 or more minutes late, domestic flights (On-Time)",
            value=kpis.delayed_15_share,
            percentile=table.percentile("delayed_15_share", kpis.delayed_15_share),
            reading=_reading(
                table.percentile("delayed_15_share", kpis.delayed_15_share),
                "frequent delays: consistent with a schedule near its limits; "
                "causes are not identified",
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
        target_sensitivity=sensitivity,
        binding_constraints=summaries(kpis.airport),
        gate_evidence=gates.summary(kpis.airport, kpis.passengers_t12m),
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
        months_covered=len(months),
        assumptions=[
            f"A load factor of {target_load_factor:.0%} is an assumed target, not a measured "
            "ceiling: flights above it are counted as capacity pressure.",
            "Equivalent departures use the airport's current average seats per departure.",
        ],
        caveats=[
            "Actual rejected demand is unknown: the headroom deficit measures how full flights ran "
            "against the target, not travellers turned away. It is not a lower bound of rejected "
            "demand, and adding the equivalent departures would not necessarily add passengers.",
            "High fares, long taxi-out times and delays are consistent with constrained supply but "
            "do not establish which constraint (gates, runways, airline choices) binds.",
            "All-cargo flights carry no seats, so they do not distort the load factor, but they "
            "do inflate departure counts.",
            *(
                [
                    f"Only {len(months)} of 12 months have seat data; missing months are unknown, "
                    "not zero, so the deficit covers the reported months only."
                ]
                if len(months) < 12
                else []
            ),
        ],
    )
