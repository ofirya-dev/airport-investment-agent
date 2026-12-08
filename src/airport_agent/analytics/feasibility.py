"""Feasibility screen: is a terminal the likely constraint, or something else?

The expansion score measures demand opportunity, and a busy airfield raises it. But an airport
whose runways or slots bind may not gain much from a terminal alone. This screen sits beside the
score and does not change it: from national percentiles the score already uses, it sorts each
airport into one of four screening categories and says what to check next.

Rules (uncalibrated screening assumptions, stated with every result):
- A signal is elevated at or above the 75th national percentile (PRESSURE_PERCENTILE).
- Demand pressure is high when load factor is elevated, or when growth and fare premium are both
  elevated. Fare premium is supporting evidence only: alone it does not count as demand pressure.
- Airfield pressure is elevated when at least two available airfield signals (taxi-out time,
  share of departures 15+ minutes late, departures per runway) are elevated.
- Missing evidence never counts as favourable: fewer than two usable airfield signals, or no load
  factor, gives "insufficient_evidence". Departures per runway is not used when passengers per
  departure are low (cargo or small aircraft inflate departures).

These are screening categories, not measured bottlenecks: no gate, terminal or slot capacity
data is in the snapshot, and nothing here estimates return.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

from airport_agent.analytics.kpis import AirportKpis, KpiTable

PRESSURE_PERCENTILE = 0.75
MIN_AIRFIELD_SIGNALS = 2
LOW_PAX_PER_DEPARTURE = 30.0

DEMAND_SIGNALS = {"load_factor": "load factor", "growth_yoy": "passenger growth"}
SUPPORTING_SIGNALS = {"fare_premium": "fare premium (supporting only)"}
AIRFIELD_SIGNALS = {
    "taxi_out_min": "taxi-out time",
    "delayed_15_share": "share of departures 15+ min late",
    "departures_per_runway": "departures per runway",
}

PROFITABILITY_NOTE = (
    "Demand opportunity is not profitability. Project capex, operating costs, the share of extra "
    "traffic the airport would capture as revenue, and actual terminal and gate capacity are not "
    "in the data, and extra throughput is not guaranteed, so the score alone cannot establish "
    "project profitability; payback_screen gives a simple payback from the investor's capex "
    "and the airport's filed revenue and margin."
)

METHOD = (
    "Screening rules, not calibrated: a signal is elevated at or above the "
    f"{PRESSURE_PERCENTILE:.0%} national percentile. High demand = elevated load factor, or "
    "elevated growth and fare premium together. Elevated airfield pressure = at least "
    f"{MIN_AIRFIELD_SIGNALS} elevated airfield signals (taxi-out, delays, departures per runway). "
    f"Fewer than {MIN_AIRFIELD_SIGNALS} usable airfield signals or no load factor = insufficient "
    "evidence."
)


class FeasibilityStatus(StrEnum):
    INVESTIGATE_TERMINAL_EXPANSION = "investigate_terminal_expansion"
    POTENTIAL_AIRFIELD_CONSTRAINT = "potential_airfield_constraint"
    WEAK_DEMAND_SIGNAL = "weak_demand_signal"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


# Order for a terminal-investment shortlist: high demand without an airfield constraint first,
# then high demand where the airfield may bind, then what the data cannot settle, then weak demand.
TERMINAL_FIT_PRIORITY = {
    FeasibilityStatus.INVESTIGATE_TERMINAL_EXPANSION: 0,
    FeasibilityStatus.POTENTIAL_AIRFIELD_CONSTRAINT: 1,
    FeasibilityStatus.INSUFFICIENT_EVIDENCE: 2,
    FeasibilityStatus.WEAK_DEMAND_SIGNAL: 3,
}
TERMINAL_FIT_METHOD = (
    "Terminal-fit order: the ranked airports grouped by feasibility status (candidates for "
    "terminal due diligence, then potential airfield constraints, insufficient evidence, weak "
    "demand) and by score within each group. A sourced cap on passengers or gates places an "
    "airport after the airfield group; a sourced cap on flights (slots, hourly limits) moves a "
    "terminal candidate into it. A reading of the same evidence for a terminal investment; the "
    "opportunity score and its rank do not change."
)


class ConstraintSignal(BaseModel):
    signal: str  # KPI field
    group: str  # demand | supporting | airfield
    percentile: float | None  # None: unavailable or not used
    elevated: bool
    note: str | None = None

    def summary(self) -> str:
        """Compact form for tool output, e.g. 'airfield taxi_out_min p91 elevated'."""
        if self.percentile is None:
            return f"{self.group} {self.signal} {self.note or 'unavailable'}"
        flag = " elevated" if self.elevated else ""
        return f"{self.group} {self.signal} p{round(100 * self.percentile)}{flag}"


class Feasibility(BaseModel):
    status: FeasibilityStatus
    signals: list[ConstraintSignal]
    implication: str
    due_diligence: list[str]


_DUE_DILIGENCE = {
    FeasibilityStatus.POTENTIAL_AIRFIELD_CONSTRAINT: [
        "runway capacity and peak-hour operations",
        "slot or operating-hour limits",
        "gate utilisation by hour",
        "airline plans for the airport",
    ],
    FeasibilityStatus.INVESTIGATE_TERMINAL_EXPANSION: [
        "terminal and gate capacity against peak-hour passengers",
        "airline commitments to add flights",
        "project capex and the revenue the airport would capture",
    ],
    FeasibilityStatus.WEAK_DEMAND_SIGNAL: [
        "whether growth persists and seats are filling before committing capital",
    ],
    FeasibilityStatus.INSUFFICIENT_EVIDENCE: [
        "the missing operational data (On-Time delays and taxi-out) before screening",
    ],
}


def classify(
    percentiles: dict[str, float | None], *, departures_inflated: bool = False
) -> Feasibility:
    """Screen one airport from its national percentiles (KPI field -> 0..1 or None)."""
    signals: list[ConstraintSignal] = []
    for group, labels in (
        ("demand", DEMAND_SIGNALS),
        ("supporting", SUPPORTING_SIGNALS),
        ("airfield", AIRFIELD_SIGNALS),
    ):
        for field in labels:
            pct = percentiles.get(field)
            note = None
            if field == "departures_per_runway" and departures_inflated and pct is not None:
                pct, note = None, "not used: low passengers per departure inflate departures"
            elif pct is None:
                note = "unavailable"
            signals.append(
                ConstraintSignal(
                    signal=field,
                    group=group,
                    percentile=None if pct is None else round(pct, 4),
                    elevated=pct is not None and pct >= PRESSURE_PERCENTILE,
                    note=note,
                )
            )
    by_field = {s.signal: s for s in signals}
    airfield = [s for s in signals if s.group == "airfield" and s.percentile is not None]
    elevated_airfield = sum(s.elevated for s in airfield)
    load_factor = by_field["load_factor"]
    high_demand = load_factor.elevated or (
        by_field["growth_yoy"].elevated and by_field["fare_premium"].elevated
    )

    if load_factor.percentile is None or len(airfield) < MIN_AIRFIELD_SIGNALS:
        status = FeasibilityStatus.INSUFFICIENT_EVIDENCE
        implication = (
            "Not enough evidence to screen: "
            + (
                "load factor is unavailable"
                if load_factor.percentile is None
                else f"only {len(airfield)} usable airfield signal(s)"
            )
            + ". The opportunity score stands, but no feasibility conclusion is drawn."
        )
    elif not high_demand:
        status = FeasibilityStatus.WEAK_DEMAND_SIGNAL
        implication = (
            "Demand pressure is not established: load factor is below the "
            f"{PRESSURE_PERCENTILE:.0%} national percentile"
            + (", even though growth is high" if by_field["growth_yoy"].elevated else "")
            + ". A high score here rests on other components; confirm demand before a terminal."
        )
    elif elevated_airfield >= MIN_AIRFIELD_SIGNALS:
        status = FeasibilityStatus.POTENTIAL_AIRFIELD_CONSTRAINT
        implication = (
            "Strong demand opportunity, but terminal-only expansion may not resolve the limiting "
            "constraint. Investigate runway capacity, slots, gate utilisation and peak-hour "
            "operations before advancing the project."
        )
    else:
        status = FeasibilityStatus.INVESTIGATE_TERMINAL_EXPANSION
        implication = (
            "Candidate for terminal-expansion due diligence. Available airfield indicators do not "
            "show strong pressure, but actual terminal capacity and gate utilisation are not "
            "established."
        )
    return Feasibility(
        status=status,
        signals=signals,
        implication=implication,
        due_diligence=list(_DUE_DILIGENCE[status]),
    )


def assess(kpis: AirportKpis, table: KpiTable) -> Feasibility:
    """Screen one airport against the national reference universe."""
    fields = [*DEMAND_SIGNALS, *SUPPORTING_SIGNALS, *AIRFIELD_SIGNALS]
    percentiles = {f: table.percentile(f, getattr(kpis, f)) for f in fields}
    inflated = (kpis.passengers_per_departure or 0) < LOW_PAX_PER_DEPARTURE
    return classify(percentiles, departures_inflated=inflated)
