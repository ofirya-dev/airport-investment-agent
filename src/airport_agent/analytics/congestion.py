"""Congestion comparison: how hard each airport's airfield and schedule are being pushed.

Five indicators, each placed as a percentile among US airports with at least 100k passengers.
The index is their unweighted mean (0..100; higher = more congested). Equal weights are a
deliberate choice: there is no defensible basis for ranking one indicator over another here.
"""

from __future__ import annotations

from pydantic import BaseModel

from airport_agent.analytics import gates
from airport_agent.analytics.constraints import COVERAGE_NOTE, summaries
from airport_agent.analytics.kpis import KpiTable

INDICATORS: dict[str, str] = {
    "taxi_out_min": "average taxi-out time, minutes (On-Time): queues for the runway",
    "dep_delay_min": "average departure delay, minutes (On-Time)",
    "delayed_15_share": "share of departures 15+ minutes late (On-Time)",
    "departures_per_runway": "annual departures per runway (T-100 / OurAirports)",
    "load_factor": "share of seats filled (T-100): pressure on the terminal side",
}


class Indicator(BaseModel):
    metric: str
    description: str
    value: float | None
    percentile: float | None


class AirportCongestion(BaseModel):
    airport: str
    name: str
    index: float | None
    indicators: list[Indicator]
    runways: int | None
    departures_t12m: int
    ontime_flights_t12m: int | None


class CongestionComparison(BaseModel):
    airports: list[AirportCongestion]
    unknown: list[str]
    period: str
    method: str
    caveats: list[str]
    # Sourced legal or regulatory limits per airport (constraints.py); not part of the index.
    binding_constraints: dict[str, list[str]] = {}
    constraints_note: str = COVERAGE_NOTE
    # Sourced gate counts per airport (gates.py), not part of the index; absent = not checked.
    gate_evidence: dict[str, str] = {}
    gates_note: str = gates.COVERAGE_NOTE


def compare_congestion(airports: list[str], table: KpiTable) -> CongestionComparison:
    results: list[AirportCongestion] = []
    unknown: list[str] = []
    for code in dict.fromkeys(a.upper() for a in airports):
        kpis = table.get(code)
        if kpis is None:
            unknown.append(code)
            continue
        indicators = [
            Indicator(
                metric=metric,
                description=description,
                value=getattr(kpis, metric),
                percentile=table.percentile(metric, getattr(kpis, metric)),
            )
            for metric, description in INDICATORS.items()
        ]
        known = [i.percentile for i in indicators if i.percentile is not None]
        results.append(
            AirportCongestion(
                airport=kpis.airport,
                name=kpis.name,
                index=round(100 * sum(known) / len(known), 1) if known else None,
                indicators=indicators,
                runways=kpis.runways,
                departures_t12m=kpis.departures_t12m,
                ontime_flights_t12m=kpis.ontime_flights_t12m,
            )
        )
    results.sort(key=lambda r: -(r.index or 0))
    return CongestionComparison(
        binding_constraints={r.airport: s for r in results if (s := summaries(r.airport))},
        gate_evidence={
            r.airport: line
            for r in results
            if (line := gates.summary(r.airport, table.rows[r.airport].passengers_t12m))
        },
        airports=results,
        unknown=unknown,
        period=f"T-100 {table.t12m_label}; On-Time {table.ontime_label}",
        method=(
            "Index = mean percentile of the five indicators among US airports with "
            "100k+ passengers."
        ),
        caveats=[
            "On-Time covers domestic flights of the larger (reporting) carriers only.",
            "Runway count is not runway capacity: configuration, length and airspace matter too.",
            "Local operating limits (curfews, passenger caps, slot rules) are not in the index; "
            "sourced ones are listed in binding_constraints.",
        ],
    )
