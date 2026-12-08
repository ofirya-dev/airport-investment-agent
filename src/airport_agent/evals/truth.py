"""Ground truth for golden-set checks, computed from the same analytics the agent's tools call.

Nothing here is hand-typed: every expected value comes from running an analytics function on the
current data snapshot. Besides the expected value, each check also returns every number in the
analytics result it came from (the reference pool), so the scorer can tell a supported number
(e.g. a percentile the answer quotes for context) from an invented one.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Literal

from pydantic import BaseModel

from airport_agent.analytics.congestion import compare_congestion
from airport_agent.analytics.geography import airports_in_states, region_states, resolve_airport
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.long_haul import DEFAULT_THRESHOLD_MI, long_haul_share
from airport_agent.analytics.payback import payback_screen
from airport_agent.analytics.scoring import Weights, rank_airports
from airport_agent.analytics.unmet_demand import DEFAULT_TARGET_LOAD_FACTOR, unmet_demand
from airport_agent.evals.golden import Case, Check


class GroundTruthError(ValueError):
    """A check cannot be resolved: unknown metric, missing parameter or a broken premise."""


class Expected(BaseModel):
    label: str
    kind: Literal["number", "codes", "absent"]
    value: float | None = None
    tolerance: float = 0.02
    codes: list[str] = []
    # Words that also count as naming an airport (its city), keyed by code.
    aliases: dict[str, list[str]] = {}


class Truth(BaseModel):
    expected: list[Expected]
    reference: list[float]  # every number in the analytics results behind the checks
    associations: list[Expected] = []  # one number per airport, codes=[airport], aliases set


def numbers_in(value: Any) -> Iterator[float]:
    """Every int/float inside a JSON-like structure (bools excluded)."""
    if isinstance(value, bool):
        return
    if isinstance(value, int | float):
        yield float(value)
    elif isinstance(value, dict):
        for item in value.values():
            yield from numbers_in(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from numbers_in(item)


def _require[T](value: T | None, what: str, check: Check) -> T:
    if value is None:
        raise GroundTruthError(f"{check.metric} needs `{what}`")
    return value


def _field(result: BaseModel, name: str, check: Check) -> float:
    if name not in type(result).model_fields:
        raise GroundTruthError(f"unknown field {name!r} for {check.metric}")
    value = getattr(result, name)
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise GroundTruthError(f"{check.metric} for {check.airport} has no numeric value")
    return float(value)


def _aliases(codes: list[str], table: KpiTable) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for code in codes:
        row = table.get(code)
        out[code] = [row.city] if row is not None and row.city else []
    return out


def resolve_check(check: Check, table: KpiTable) -> tuple[Expected, list[float]]:
    """The expected value for one check and the numbers of the result it was read from."""
    family, _, field = check.metric.partition(".")
    label = check.metric + (f" {check.airport}" if check.airport else "")

    if family == "absent":
        airport = _require(check.airport, "airport", check)
        if table.get(airport) is not None:
            raise GroundTruthError(f"{airport} has traffic in the snapshot; the case is stale")
        return Expected(label=label, kind="absent"), []

    if family == "resolve":
        query = _require(check.query, "query", check)
        resolution = resolve_airport(query, table)
        if not resolution.candidates:
            raise GroundTruthError(f"{query!r} resolves to no airport")
        codes = [resolution.candidates[0].airport]
        expected = Expected(
            label=f"resolve {query!r}", kind="codes", codes=codes, aliases=_aliases(codes, table)
        )
        return expected, []

    if family == "kpi":
        airport = _require(check.airport, "airport", check)
        row = table.get(airport)
        if row is None:
            raise GroundTruthError(f"{airport} is not in the snapshot")
        value = _field(row, field, check)
        return Expected(label=label, kind="number", value=value, tolerance=check.tolerance), [value]

    if family == "long_haul":
        airport = _require(check.airport, "airport", check)
        threshold = check.threshold or DEFAULT_THRESHOLD_MI
        result = long_haul_share(airport, table, threshold)
        if result is None:
            raise GroundTruthError(f"{airport} is not in the snapshot")
        value = _field(result, field, check)
        expected = Expected(
            label=f"{label} >= {threshold} mi",
            kind="number",
            value=value,
            tolerance=check.tolerance,
        )
        return expected, list(numbers_in(result.model_dump(mode="json")))

    if family == "unmet_demand":
        airport = _require(check.airport, "airport", check)
        target = check.target_load_factor or DEFAULT_TARGET_LOAD_FACTOR
        unmet = unmet_demand(airport, table, target)
        if unmet is None:
            raise GroundTruthError(f"{airport} is not in the snapshot")
        value = _field(unmet, field, check)
        expected = Expected(label=label, kind="number", value=value, tolerance=check.tolerance)
        return expected, list(numbers_in(unmet.model_dump(mode="json")))

    if family == "payback":
        airport = _require(check.airport, "airport", check)
        capex = _require(check.capex_usd, "capex_usd", check)
        try:
            screen = payback_screen(
                airport,
                table,
                capex_usd=capex,
                added_annual_enplanements=check.added_annual_enplanements,
                target_payback_years=check.target_payback_years,
            )
        except ValueError as exc:
            raise GroundTruthError(f"{check.metric}: {exc}") from exc
        if screen is None:
            raise GroundTruthError(f"{airport} is not in the snapshot")
        value = _field(screen, field, check)
        expected = Expected(label=label, kind="number", value=value, tolerance=check.tolerance)
        return expected, list(numbers_in(screen.model_dump(mode="json")))

    if family == "congestion":
        airport = _require(check.airport, "airport", check)
        comparison = compare_congestion([airport], table)
        if not comparison.airports:
            raise GroundTruthError(f"{airport} is not in the snapshot")
        found = comparison.airports[0]
        if field == "index":
            raw: float | None = found.index
        else:
            by_metric = {i.metric: i.value for i in found.indicators}
            if field not in by_metric:
                raise GroundTruthError(f"unknown congestion indicator {field!r}")
            raw = by_metric[field]
        if raw is None:
            raise GroundTruthError(f"{check.metric} for {airport} is unavailable")
        expected = Expected(label=label, kind="number", value=raw, tolerance=check.tolerance)
        return expected, list(numbers_in(comparison.model_dump(mode="json")))

    if family == "ranking":
        if check.region:
            states = region_states(check.region)
            if states is None:
                raise GroundTruthError(f"unknown region {check.region!r}")
            candidates = airports_in_states(states, table)
        else:
            candidates = _require(check.airports, "region or airports", check)
        weights = Weights(**check.weights) if check.weights else None
        ranking = rank_airports(candidates, table, weights)
        pool = list(numbers_in(ranking.model_dump(mode="json")))
        if field == "top":
            codes = [s.airport for s in ranking.scores[: check.n]]
            expected = Expected(
                label=f"ranking top {check.n}" + (f" {check.region}" if check.region else ""),
                kind="codes",
                codes=codes,
                aliases=_aliases(codes, table),
            )
            return expected, pool
        if field == "score":
            airport = _require(check.airport, "airport", check)
            scores = {s.airport: s.score for s in ranking.scores}
            if airport not in scores:
                raise GroundTruthError(f"{airport} is not ranked")
            expected = Expected(
                label=label, kind="number", value=scores[airport], tolerance=check.tolerance
            )
            return expected, pool

    raise GroundTruthError(f"unknown metric {check.metric!r}")


def case_truth(case: Case, table: KpiTable) -> Truth:
    expected: list[Expected] = []
    reference: list[float] = []
    for check in case.checks:
        item, pool = resolve_check(check, table)
        expected.append(item)
        reference.extend(pool)
        if item.value is not None:
            reference.append(item.value)
    associations: list[Expected] = []
    for assoc in case.associations:
        check = Check(metric=assoc.metric, airport=assoc.airport, tolerance=assoc.tolerance)
        item, pool = resolve_check(check, table)
        reference.extend(pool)
        associations.append(
            item.model_copy(
                update={"codes": [assoc.airport], "aliases": {assoc.airport: assoc.aliases}}
            )
        )
    return Truth(expected=expected, reference=reference, associations=associations)
