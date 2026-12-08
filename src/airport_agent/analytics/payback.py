"""Simple payback screen for a terminal investment, from the investor's own inputs.

The data cannot say what a terminal costs or how many extra passengers it will carry, so those
come from the person asking, never from the agent. What the data can supply is the airport's
revenue base: operating revenue per enplanement and the operating margin before depreciation,
both from its FAA Form 127 filing (CATS). Either can be overridden.

    annual operating cash = added enplanements x revenue per enplanement x margin
    simple payback (years) = capex / annual operating cash

Undiscounted, before financing and taxes, and on the airport's historical average revenue per
passenger, which new capacity may not earn. The range moves added enplanements and revenue per
enplanement together by +/-20%. When an input is missing the result names it and gives reference
points from the data instead of a figure. At an airport with a sourced passenger or gate cap no
payback is computed: whether the added passengers would be allowed is not known, so the result
states the cap instead.

Given a target payback period instead of a traffic figure, the screen runs the same formula
backwards: the added enplanements a year the project would need to carry to pay back in that
period, and their share of the airport's current traffic. A requirement, not a forecast.
"""

from __future__ import annotations

from typing import NamedTuple

from pydantic import BaseModel

from airport_agent.analytics.constraints import TERMINAL_CAP_KINDS, constraints_for
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.revenue import financials_by_airport
from airport_agent.analytics.store import Store
from airport_agent.data.sources.cats import TABLE as CATS_TABLE

SENSITIVITY = 0.20
# Below this filed margin the airport runs near break-even (207 of 434 FY2025 filings), so a
# payback on it would be meaningless; the investor's own margin assumption is asked for instead.
MIN_FILED_MARGIN = 0.05

ASSUMPTIONS = [
    "Capex and added enplanements are the investor's inputs, not estimates from the data.",
    "Revenue per enplanement and the margin are the airport's whole-airport historical "
    "averages (FAA Form 127) unless overridden; extra passengers may earn a different amount.",
    "Simple payback: undiscounted, before financing, taxes and ramp-up; constant annual cash.",
    f"Range: added enplanements and revenue per enplanement both {SENSITIVITY:.0%} lower "
    f"(slow end) or {SENSITIVITY:.0%} higher (fast end).",
    "US terminals are usually funded through passenger facility charges, bonds repaid in "
    "airline rates and federal grants, not from the operating margin alone; a payback on the "
    "margin is a conservative screen, not the project's financing case.",
]


class ReferencePoints(BaseModel):
    """Figures from the data to help choose an added-enplanements input; not defaults."""

    enplanements_t12m: int  # T-100 departing passengers, trailing twelve months
    passenger_growth_t12m: int | None  # change vs the prior twelve months
    filed_enplanements: int | None  # as filed on Form 127 for the fiscal year


class Scenario(BaseModel):
    """A payback computed on an added-passenger figure taken from the data, labelled as such."""

    label: str
    added_annual_enplanements: int
    payback_years: float | None


class PaybackScreen(BaseModel):
    airport: str
    name: str
    capex_usd: float | None
    added_annual_enplanements: int | None
    revenue_per_enplanement: float | None
    revenue_source: str  # "FAA Form 127 FYxxxx" or "user"
    operating_margin: float | None  # share of revenue left after operating costs
    margin_source: str
    annual_operating_cash_usd: float | None
    payback_years: float | None
    payback_years_range: tuple[float, float] | None  # (fast end, slow end)
    needs: list[str]  # inputs to ask the investor for; empty when the figure is computed
    reference: ReferencePoints
    # With capex but no traffic input: the payback if the project carried last year's passenger
    # growth again each year. A scenario from the data, not a forecast; the user's figure wins.
    scenarios: list[Scenario] = []
    # With capex and the user's target payback period: the added enplanements a year needed to
    # meet it (capex / (target x revenue per enplanement x margin)). Range on revenue per
    # enplanement only (+/-20%), as (low, high); share is of T12M enplanements.
    target_payback_years: float | None = None
    required_added_annual_enplanements: int | None = None
    required_range: tuple[int, int] | None = None
    required_share_of_t12m: float | None = None
    # Sourced passenger or gate caps; when present no payback is computed (see module docstring).
    not_computed_because: list[str] = []
    assumptions: list[str] = ASSUMPTIONS


def _has_cats(store: Store) -> bool:
    return CATS_TABLE in {t["table"] for t in store.manifest["tables"]}


class _Filing(NamedTuple):
    revenue_per_enplanement: float | None
    margin: float | None  # operating revenue less operating expenses before depreciation
    enplanements: int | None


def _filing(store: Store, code: str) -> tuple[int | None, _Filing | None]:
    if not _has_cats(store):
        return None, None
    year, by_iata = financials_by_airport(store)
    f = by_iata.get(code)
    if f is None:
        return year, None
    row = store.query(
        f"SELECT operating_revenue_usd AS rev, operating_expenses_before_depreciation_usd AS cost "
        f"FROM {CATS_TABLE} WHERE airport = ? AND fiscal_year = ?",
        [f.faa_loc_id, year],
    )
    rev = row[0]["rev"] if row else None
    cost = row[0]["cost"] if row else None
    margin = (rev - cost) / rev if rev and cost is not None and rev > 0 else None
    return year, _Filing(f.revenue_per_enplanement, margin, f.enplanements)


def payback_screen(
    airport: str,
    table: KpiTable,
    capex_usd: float | None = None,
    added_annual_enplanements: int | None = None,
    revenue_per_enplanement: float | None = None,
    operating_margin: float | None = None,
    target_payback_years: float | None = None,
) -> PaybackScreen | None:
    """Simple payback for one airport, or None if the airport is not in the snapshot."""
    if target_payback_years is not None and target_payback_years <= 0:
        raise ValueError("target_payback_years must be greater than 0")
    kpis = table.get(airport)
    if kpis is None:
        return None
    year, filing = _filing(table.store, kpis.airport)
    filed_rpe = filing.revenue_per_enplanement if filing else None
    filed_margin = filing.margin if filing else None
    rpe = revenue_per_enplanement if revenue_per_enplanement is not None else filed_rpe
    thin = operating_margin is None and filed_margin is not None and filed_margin < MIN_FILED_MARGIN
    margin = operating_margin if operating_margin is not None else (None if thin else filed_margin)
    rpe_source = "user" if revenue_per_enplanement is not None else f"FAA Form 127 FY{year}"
    margin_source = (
        "user"
        if operating_margin is not None
        else f"FAA Form 127 FY{year}, operating revenue less operating expenses before depreciation"
    )

    needs = []
    if capex_usd is None:
        needs.append("capex_usd: the project's capital cost")
    if added_annual_enplanements is None:
        needs.append("added_annual_enplanements: extra passengers a year the project would carry")
    if rpe is None:
        needs.append("revenue_per_enplanement: no Form 127 figure for this airport")
    if margin is None:
        needs.append(
            f"operating_margin: the filed margin ({filed_margin:.1%}) is too thin to fund capex "
            "from operations; give the margin the project would earn"
            if thin and filed_margin is not None
            else "operating_margin: no Form 127 figure for this airport"
        )

    caps = [
        f"{c.kind.replace('_', ' ')}: {c.detail} Whether the added passengers would be allowed "
        "under it is not checked, so no payback is computed on them."
        for c in constraints_for(kpis.airport)
        if c.kind in TERMINAL_CAP_KINDS
    ]

    cash = years = span = None
    if (
        not caps
        and capex_usd is not None
        and added_annual_enplanements is not None
        and rpe is not None
        and margin is not None
    ):
        cash = added_annual_enplanements * rpe * margin
        if cash > 0:
            years = round(capex_usd / cash, 1)
            fast = capex_usd / (cash * (1 + SENSITIVITY) ** 2)
            slow = capex_usd / (cash * (1 - SENSITIVITY) ** 2)
            span = (round(fast, 1), round(slow, 1))
        cash = round(cash, 0)

    required = required_range = share = None
    if (
        not caps
        and capex_usd is not None
        and target_payback_years is not None
        and rpe is not None
        and margin is not None
        and rpe * margin > 0
    ):
        need = capex_usd / (target_payback_years * rpe * margin)
        required = round(need)
        required_range = (
            round(need / (1 + SENSITIVITY)),
            round(need / (1 - SENSITIVITY)),
        )
        share = round(need / kpis.passengers_t12m, 3) if kpis.passengers_t12m else None
        if added_annual_enplanements is None:  # the figure is computed, so not asked for
            needs = [n for n in needs if not n.startswith("added_annual_enplanements")]

    growth = (
        kpis.passengers_t12m - kpis.passengers_prior_t12m
        if kpis.passengers_prior_t12m is not None
        else None
    )
    scenarios = []
    if (
        not caps
        and capex_usd is not None
        and added_annual_enplanements is None
        and growth is not None
        and growth > 0
        and rpe is not None
        and margin is not None
    ):
        cash_g = growth * rpe * margin
        scenarios.append(
            Scenario(
                label="last year's passenger growth, carried again each year",
                added_annual_enplanements=growth,
                payback_years=round(capex_usd / cash_g, 1) if cash_g > 0 else None,
            )
        )
    return PaybackScreen(
        airport=kpis.airport,
        name=kpis.name,
        capex_usd=capex_usd,
        added_annual_enplanements=added_annual_enplanements,
        revenue_per_enplanement=None if rpe is None else round(rpe, 2),
        revenue_source=rpe_source,
        operating_margin=round(margin, 3)
        if margin is not None
        else (round(filed_margin, 3) if filed_margin is not None else None),
        margin_source=margin_source,
        annual_operating_cash_usd=cash,
        payback_years=years,
        payback_years_range=span,
        needs=needs,
        scenarios=scenarios,
        not_computed_because=caps,
        target_payback_years=target_payback_years,
        required_added_annual_enplanements=required,
        required_range=required_range,
        required_share_of_t12m=share,
        reference=ReferencePoints(
            enplanements_t12m=kpis.passengers_t12m,
            passenger_growth_t12m=growth,
            filed_enplanements=filing.enplanements if filing else None,
        ),
    )
