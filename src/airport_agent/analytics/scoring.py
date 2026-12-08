"""Expansion-opportunity score: a transparent, weighted blend of KPI percentiles.

Each component is the airport's percentile within the reference universe (US airports with at
least 100k passengers a year), so 0.8 means "higher than 80% of comparable airports". The score
is the weighted sum, scaled to 0..100. Weights are explicit, returned with every result, and
tested for robustness: if moving any single weight by +/-10 points changes the top of the
ranking, its membership or its order, the result says so, with how often each airport comes first;
scores within NEAR_TIE_POINTS of the leader are reported as a near tie.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from airport_agent.analytics.feasibility import (
    LOW_PAX_PER_DEPARTURE,
    PROFITABILITY_NOTE,
    FeasibilityStatus,
    assess,
)
from airport_agent.analytics.feasibility import (
    METHOD as FEASIBILITY_METHOD,
)
from airport_agent.analytics.kpis import UNIVERSE_MIN_PASSENGERS, AirportKpis, KpiTable

# component -> (KPI field, why it matters for terminal investment)
COMPONENTS: dict[str, tuple[str, str]] = {
    "growth": ("growth_yoy", "passenger growth, T12M vs prior T12M: demand is rising"),
    "utilisation": ("load_factor", "seats filled: demand is pressing on current capacity"),
    "scale": ("passengers_t12m", "passenger volume: the revenue base a terminal serves"),
    "pricing": ("fare_premium", "fares above the distance norm: supply looks constrained"),
    "airfield": ("departures_per_runway", "departures per runway: airfield intensity"),
}
NEUTRAL_PERCENTILE = 0.5  # used, and flagged, when a KPI is unavailable for an airport
SENSITIVITY_STEP = 0.10


class Weights(BaseModel):
    growth: float = Field(0.30, ge=0)
    utilisation: float = Field(0.25, ge=0)
    scale: float = Field(0.20, ge=0)
    pricing: float = Field(0.15, ge=0)
    airfield: float = Field(0.10, ge=0)

    @model_validator(mode="after")
    def _not_all_zero(self) -> Weights:
        if sum(self.as_dict().values()) <= 0:
            raise ValueError("at least one weight must be positive")
        return self

    def as_dict(self) -> dict[str, float]:
        return {name: float(getattr(self, name)) for name in COMPONENTS}

    def normalised(self) -> dict[str, float]:
        weights = self.as_dict()
        total = sum(weights.values())
        return {name: value / total for name, value in weights.items()}


class Component(BaseModel):
    name: str
    metric: str
    value: float | None
    percentile: float
    weight: float
    points: float  # contribution to the 0..100 score
    imputed: bool


class AirportScore(BaseModel):
    rank: int
    airport: str
    name: str
    state: str | None
    hub_class: str | None
    score: float
    components: list[Component]
    flags: list[str]
    # Feasibility screen beside the score (it does not change the score or the order).
    feasibility_status: FeasibilityStatus | None = None
    constraint_signals: list[str] = []  # e.g. 'airfield taxi_out_min p91 elevated'
    investment_implication: str | None = None
    required_due_diligence: list[str] = []


class Excluded(BaseModel):
    airport: str
    reason: str


NEAR_TIE_POINTS = 3.0  # score points: closer than this to the leader is effectively a tie


class Robustness(BaseModel):
    stable: bool  # the same top-N airports in the same order under every weight variant
    top_n: int
    changes: list[str]  # weight variants that change the top-N airports or their order
    variants: int = 0  # weight variants tried (each weight +/-10 points)
    leaders: dict[str, int] = {}  # airport -> variants (of `variants`) that rank it first
    near_tie: list[str] = []  # the leader and every airport within NEAR_TIE_POINTS of it


class Ranking(BaseModel):
    scores: list[AirportScore]
    excluded: list[Excluded]
    weights: dict[str, float]
    robustness: Robustness
    period: str
    method: str
    assumptions: list[str]
    feasibility_method: str = FEASIBILITY_METHOD
    profitability_note: str = PROFITABILITY_NOTE


def _score(
    kpis: AirportKpis, table: KpiTable, weights: dict[str, float]
) -> tuple[float, list[Component]]:
    components = []
    for name, (metric, _why) in COMPONENTS.items():
        value = getattr(kpis, metric)
        percentile = table.percentile(metric, value)
        imputed = percentile is None
        pct = NEUTRAL_PERCENTILE if percentile is None else percentile
        components.append(
            Component(
                name=name,
                metric=metric,
                value=value,
                percentile=round(pct, 4),
                weight=round(weights[name], 4),
                points=round(100 * weights[name] * pct, 2),
                imputed=imputed,
            )
        )
    return round(sum(c.points for c in components), 1), components


def _flags(kpis: AirportKpis, components: list[Component]) -> list[str]:
    flags = [f"{c.metric} unavailable; treated as the median" for c in components if c.imputed]
    if (kpis.passengers_per_departure or 0) < LOW_PAX_PER_DEPARTURE:
        flags.append(
            f"under {LOW_PAX_PER_DEPARTURE:.0f} passengers per departure: small aircraft or "
            "all-cargo flights dominate, so departure-based measures overstate passenger activity"
        )
    return flags


def _order(candidates: list[AirportKpis], table: KpiTable, weights: dict[str, float]) -> list[str]:
    scored = [(_score(k, table, weights)[0], k.airport) for k in candidates]
    return [airport for _score_value, airport in sorted(scored, key=lambda s: (-s[0], s[1]))]


def _robustness(candidates: list[AirportKpis], table: KpiTable, base: Weights) -> Robustness:
    top_n = min(3, len(candidates))
    normalised = base.normalised()
    baseline = _order(candidates, table, normalised)[:top_n]
    scores = {k.airport: _score(k, table, normalised)[0] for k in candidates}
    leader_score = scores[baseline[0]]
    near_tie = [a for a in baseline if leader_score - scores[a] < NEAR_TIE_POINTS]
    changes: list[str] = []
    leaders: dict[str, int] = {}
    variants = 0
    for name in COMPONENTS:
        for delta in (-SENSITIVITY_STEP, SENSITIVITY_STEP):
            raw = base.as_dict()
            raw[name] = max(0.0, raw[name] + delta)
            if sum(raw.values()) <= 0:
                continue
            variants += 1
            top = _order(candidates, table, Weights(**raw).normalised())[:top_n]
            leaders[top[0]] = leaders.get(top[0], 0) + 1
            if top != baseline:
                what = "becomes" if set(top) != set(baseline) else "reorders to"
                changes.append(f"{name} {delta:+.0%}: top {top_n} {what} {', '.join(top)}")
    return Robustness(
        stable=not changes,
        top_n=top_n,
        changes=changes,
        variants=variants,
        leaders=dict(sorted(leaders.items(), key=lambda item: (-item[1], item[0]))),
        near_tie=near_tie if len(near_tie) > 1 else [],
    )


def rank_airports(airports: list[str], table: KpiTable, weights: Weights | None = None) -> Ranking:
    """Score and rank the given airports. Airports below the universe size are excluded."""
    weights = weights or Weights()
    normalised = weights.normalised()
    candidates: list[AirportKpis] = []
    excluded: list[Excluded] = []
    for code in dict.fromkeys(a.upper() for a in airports):
        kpis = table.get(code)
        if kpis is None:
            excluded.append(
                Excluded(airport=code, reason="no T-100 passenger traffic in the period")
            )
        elif kpis.passengers_t12m < UNIVERSE_MIN_PASSENGERS:
            excluded.append(
                Excluded(
                    airport=code,
                    reason=(
                        f"{kpis.passengers_t12m:,} passengers in T12M, "
                        f"below the {UNIVERSE_MIN_PASSENGERS:,} threshold"
                    ),
                )
            )
        else:
            candidates.append(kpis)

    feasibility = {k.airport: assess(k, table) for k in candidates}
    scored = []
    for kpis in candidates:
        score, components = _score(kpis, table, normalised)
        scored.append((score, kpis, components))
    scored.sort(key=lambda s: (-s[0], s[1].airport))

    return Ranking(
        scores=[
            AirportScore(
                rank=i,
                airport=kpis.airport,
                name=kpis.name,
                state=kpis.state,
                hub_class=kpis.hub_class,
                score=score,
                components=components,
                flags=_flags(kpis, components),
                feasibility_status=feasibility[kpis.airport].status,
                constraint_signals=[x.summary() for x in feasibility[kpis.airport].signals],
                investment_implication=feasibility[kpis.airport].implication,
                required_due_diligence=feasibility[kpis.airport].due_diligence,
            )
            for i, (score, kpis, components) in enumerate(scored, start=1)
        ],
        excluded=excluded,
        weights={k: round(v, 4) for k, v in normalised.items()},
        robustness=_robustness(candidates, table, weights)
        if candidates
        else Robustness(stable=True, top_n=0, changes=[]),
        period=f"T-100 {table.t12m_label}; On-Time {table.ontime_label}",
        method=(
            "Score = 100 x sum(weight x percentile). Percentiles are within US airports with at "
            f"least {UNIVERSE_MIN_PASSENGERS:,} passengers in the trailing twelve months."
        ),
        assumptions=[f"{name}: {why}" for name, (_metric, why) in COMPONENTS.items()],
    )
