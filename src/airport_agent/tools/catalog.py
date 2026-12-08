"""The nine tools the agent can call, each a thin, typed wrapper over the deterministic analytics.

Descriptions are written for the model: when to use the tool, what it returns and what the
numbers mean. Outputs carry the data period, assumptions and caveats from the analytics, and are
trimmed (long lists become a count plus a sample) to keep the context window small.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from airport_agent.analytics.congestion import CongestionComparison, compare_congestion
from airport_agent.analytics.geography import (
    Resolution,
    airports_in_states,
    region_states,
    resolve_airport,
)
from airport_agent.analytics.kpis import UNIVERSE_MIN_PASSENGERS, KpiTable
from airport_agent.analytics.long_haul import DEFAULT_THRESHOLD_MI, LongHaulShare, long_haul_share
from airport_agent.analytics.payback import PaybackScreen, payback_screen
from airport_agent.analytics.scoring import (
    AirportScore,
    Excluded,
    Robustness,
    Weights,
    rank_airports,
)
from airport_agent.analytics.unmet_demand import (
    DEFAULT_TARGET_LOAD_FACTOR,
    UnmetDemand,
    unmet_demand,
)
from airport_agent.tools.base import Tool, ToolContext, ToolError

log = logging.getLogger(__name__)

RegionName = Literal[
    "new-england",
    "middle-atlantic",
    "east-north-central",
    "west-north-central",
    "south-atlantic",
    "east-south-central",
    "west-south-central",
    "mountain",
    "pacific",
]
AirportCode = Annotated[str, Field(pattern=r"^[A-Za-z0-9]{3}$", description="IATA/FAA code")]
StateCode = Annotated[str, Field(pattern=r"^[A-Za-z]{2}$", description="two-letter state code")]

EXCLUDED_SAMPLE = 5
DEFAULT_TOP_N = 10
DEFAULT_LIST_LIMIT = 25

_REGION_HELP = (
    "US Census Bureau division. new-england = CT, MA, ME, NH, RI, VT; middle-atlantic = NJ, NY, "
    "PA; east-north-central = IL, IN, MI, OH, WI; west-north-central = IA, KS, MN, MO, ND, NE, "
    "SD; south-atlantic = DC, DE, FL, GA, MD, NC, SC, VA, WV; east-south-central = AL, KY, MS, "
    "TN; west-south-central = AR, LA, OK, TX; mountain = AZ, CO, ID, MT, NM, NV, UT, WY; "
    "pacific = AK, CA, HI, OR, WA."
)


def _code(airport: str) -> str:
    return airport.strip().upper()


def _require_known(airport: str, table: KpiTable) -> str:
    code = _code(airport)
    if table.get(code) is None:
        raise ToolError(
            f"{code} is not in the data snapshot (no T-100 passenger traffic). "
            "Use resolve_airports to find the right code."
        )
    return code


def _states_for(region: str | None, states: list[str] | None) -> list[str]:
    selected: list[str] = []
    if region is not None:
        selected += region_states(region) or []
    if states:
        selected += [s.strip().upper() for s in states]
    return list(dict.fromkeys(selected))


# --- resolve_airports -------------------------------------------------------------------------


class ResolveAirportsInput(BaseModel):
    queries: list[str] = Field(
        min_length=1,
        max_length=10,
        description='Names as the user wrote them, e.g. ["LA", "Santa Ana", "Anchorage"].',
    )


class ResolveAirportsOutput(BaseModel):
    resolutions: list[Resolution]
    note: str


def _resolve(args: ResolveAirportsInput, ctx: ToolContext) -> ResolveAirportsOutput:
    return ResolveAirportsOutput(
        resolutions=[resolve_airport(q, ctx.table) for q in args.queries],
        note=(
            "Candidates are ordered by passengers in the trailing twelve months. When a name is "
            "ambiguous, pick the busiest commercial airport unless the user says otherwise, and "
            "say which one you picked."
        ),
    )


# --- list_region_airports ---------------------------------------------------------------------


class ListRegionAirportsInput(BaseModel):
    region: RegionName | None = Field(None, description=_REGION_HELP)
    states: list[StateCode] | None = Field(
        None, max_length=20, description="Two-letter state codes; combined with region if both."
    )
    min_passengers: int | None = Field(
        None,
        ge=0,
        description=(
            "Only airports with at least this many passengers in the trailing twelve months. "
            f"Null = {UNIVERSE_MIN_PASSENGERS:,}, the size used for scoring."
        ),
    )


class ListedAirport(BaseModel):
    airport: str
    name: str
    city: str | None
    state: str | None
    hub_class: str | None
    passengers_t12m: int


class ListRegionAirportsOutput(BaseModel):
    states: list[str]
    min_passengers: int
    total: int
    airports: list[ListedAirport]
    truncated: bool
    period: str


def _list_region(args: ListRegionAirportsInput, ctx: ToolContext) -> ListRegionAirportsOutput:
    states = _states_for(args.region, args.states)
    if not states:
        raise ToolError("give a region or at least one state code")
    floor = UNIVERSE_MIN_PASSENGERS if args.min_passengers is None else args.min_passengers
    rows = [ctx.table.rows[a] for a in airports_in_states(states, ctx.table)]
    rows = [k for k in rows if k.passengers_t12m >= floor]
    return ListRegionAirportsOutput(
        states=states,
        min_passengers=floor,
        total=len(rows),
        airports=[
            ListedAirport(
                airport=k.airport,
                name=k.name,
                city=k.city,
                state=k.state,
                hub_class=k.hub_class,
                passengers_t12m=k.passengers_t12m,
            )
            for k in rows[:DEFAULT_LIST_LIMIT]
        ],
        truncated=len(rows) > DEFAULT_LIST_LIMIT,
        period=f"T-100 {ctx.table.t12m_label}",
    )


# --- airport_profile --------------------------------------------------------------------------

# KPI -> what it means; each is reported with its percentile among comparable airports.
PROFILE_METRICS: dict[str, str] = {
    "passengers_t12m": "passengers, trailing twelve months (T-100, all carriers)",
    "growth_yoy": "passenger growth vs the prior twelve months (fraction)",
    "vs_2019": "passengers vs 2019 (fraction; 0 = back to 2019)",
    "load_factor": "share of seats filled (fraction)",
    "departures_t12m": "departures, trailing twelve months, incl. cargo",
    "seats_per_departure": "average seats per departure",
    "passengers_per_departure": "average passengers per departure (low = many cargo flights)",
    "intl_departure_share": "share of departures that are international",
    "departures_per_runway": "departures per runway (airfield intensity)",
    "taxi_out_min": "average taxi-out time, minutes (On-Time)",
    "dep_delay_min": "average departure delay, minutes (On-Time)",
    "delayed_15_share": "share of departures 15+ minutes late (On-Time)",
    "cancelled_share": "share of flights cancelled (On-Time)",
    "fare_premium": "average fare vs the national fare-for-distance curve (0.1 = 10% above)",
}


class AirportProfileInput(BaseModel):
    airport: AirportCode


class ProfileMetric(BaseModel):
    metric: str
    description: str
    value: float | None
    percentile: float | None


class AirportProfileOutput(BaseModel):
    airport: str
    name: str
    city: str | None
    state: str | None
    hub_class: str | None
    runways: int | None
    in_scoring_universe: bool
    metrics: list[ProfileMetric]
    period: str
    method: str
    caveats: list[str]


def _profile(args: AirportProfileInput, ctx: ToolContext) -> AirportProfileOutput:
    table = ctx.table
    kpis = table.rows[_require_known(args.airport, table)]
    metrics = []
    for metric, description in PROFILE_METRICS.items():
        value = getattr(kpis, metric)
        metrics.append(
            ProfileMetric(
                metric=metric,
                description=description,
                value=None if value is None else float(value),
                percentile=table.percentile(metric, value),
            )
        )
    return AirportProfileOutput(
        airport=kpis.airport,
        name=kpis.name,
        city=kpis.city,
        state=kpis.state,
        hub_class=kpis.hub_class,
        runways=kpis.runways,
        in_scoring_universe=kpis.passengers_t12m >= UNIVERSE_MIN_PASSENGERS,
        metrics=metrics,
        period=f"T-100 {table.t12m_label}; On-Time {table.ontime_label}; DOT fares last 4 quarters",
        method=(
            "Percentile = share of US airports with at least "
            f"{UNIVERSE_MIN_PASSENGERS:,} passengers (T12M) that have a lower value."
        ),
        caveats=[
            "On-Time covers domestic flights of the larger (reporting) carriers only.",
            "T-100 departures include all-cargo flights.",
        ],
    )


# --- rank_airports ----------------------------------------------------------------------------


class WeightsInput(BaseModel):
    """Relative weights; they are normalised to sum to 1. Null keeps the default."""

    growth: float | None = Field(None, ge=0, description="default 0.30")
    utilisation: float | None = Field(None, ge=0, description="default 0.25")
    scale: float | None = Field(None, ge=0, description="default 0.20")
    pricing: float | None = Field(None, ge=0, description="default 0.15")
    airfield: float | None = Field(None, ge=0, description="default 0.10")

    def to_weights(self) -> Weights:
        given = {k: v for k, v in self.model_dump().items() if v is not None}
        return Weights(**given)


class RankAirportsInput(BaseModel):
    airports: list[AirportCode] | None = Field(None, max_length=60, description="Airport codes.")
    region: RegionName | None = Field(None, description=_REGION_HELP)
    states: list[StateCode] | None = Field(None, max_length=20)
    weights: WeightsInput | None = Field(
        None, description="Only when the user asks to change the emphasis; null = defaults."
    )
    top_n: int | None = Field(
        None,
        ge=1,
        le=50,
        description=f"How many ranked airports to return; null = {DEFAULT_TOP_N}.",
    )


class RankAirportsOutput(BaseModel):
    scores: list[AirportScore]
    ranked_total: int
    excluded_count: int
    excluded_sample: list[Excluded]
    weights: dict[str, float]
    robustness: Robustness
    period: str
    method: str
    assumptions: list[str]
    feasibility_method: str
    profitability_note: str
    terminal_fit_order: list[str]
    terminal_fit_method: str
    missing_data_overlap: list[str]
    bounds_method: str
    revenue_note: str | None


def _rank(args: RankAirportsInput, ctx: ToolContext) -> RankAirportsOutput:
    codes = [_code(a) for a in args.airports or []]
    states = _states_for(args.region, args.states)
    if states:
        codes += airports_in_states(states, ctx.table)
    if not codes:
        raise ToolError("give airport codes, a region or state codes")
    weights = args.weights.to_weights() if args.weights else None
    ranking = rank_airports(codes, ctx.table, weights)
    top_n = args.top_n or DEFAULT_TOP_N
    return RankAirportsOutput(
        scores=ranking.scores[:top_n],
        ranked_total=len(ranking.scores),
        excluded_count=len(ranking.excluded),
        excluded_sample=ranking.excluded[:EXCLUDED_SAMPLE],
        weights=ranking.weights,
        robustness=ranking.robustness,
        period=ranking.period,
        method=ranking.method,
        assumptions=ranking.assumptions,
        feasibility_method=ranking.feasibility_method,
        profitability_note=ranking.profitability_note,
        # The full order, though scores are cut to top_n: a terminal candidate can rank lower.
        terminal_fit_order=ranking.terminal_fit_order,
        terminal_fit_method=ranking.terminal_fit_method,
        missing_data_overlap=ranking.missing_data_overlap,
        bounds_method=ranking.bounds_method,
        revenue_note=ranking.revenue_note,
    )


# --- compare_congestion -----------------------------------------------------------------------


class CompareCongestionInput(BaseModel):
    airports: list[AirportCode] = Field(min_length=1, max_length=8)


def _congestion(args: CompareCongestionInput, ctx: ToolContext) -> CongestionComparison:
    return compare_congestion([_code(a) for a in args.airports], ctx.table)


# --- long_haul_share --------------------------------------------------------------------------


class LongHaulShareInput(BaseModel):
    airport: AirportCode
    threshold_mi: int | None = Field(
        None,
        ge=500,
        le=10_000,
        description=f"Long-haul threshold in statute miles; null = {DEFAULT_THRESHOLD_MI:,}.",
    )


def _long_haul(args: LongHaulShareInput, ctx: ToolContext) -> LongHaulShare:
    code = _require_known(args.airport, ctx.table)
    threshold = args.threshold_mi or DEFAULT_THRESHOLD_MI
    result = long_haul_share(code, ctx.table, threshold)
    if result is None:  # pragma: no cover - _require_known already checked
        raise ToolError(f"{code} is not in the data snapshot")
    return result


# --- unmet_demand -----------------------------------------------------------------------------


class UnmetDemandInput(BaseModel):
    airport: AirportCode
    target_load_factor: float | None = Field(
        None,
        ge=0.5,
        le=1.0,
        description=(f"Assumed target load factor, 0.5-1.0; null = {DEFAULT_TARGET_LOAD_FACTOR}."),
    )


def _unmet(args: UnmetDemandInput, ctx: ToolContext) -> UnmetDemand:
    code = _require_known(args.airport, ctx.table)
    target = args.target_load_factor or DEFAULT_TARGET_LOAD_FACTOR
    result = unmet_demand(code, ctx.table, target)
    if result is None:  # pragma: no cover - _require_known already checked
        raise ToolError(f"{code} is not in the data snapshot")
    return result


# --- payback_screen ---------------------------------------------------------------------------


class PaybackScreenInput(BaseModel):
    airport: AirportCode
    capex_usd: float | None = Field(
        None, gt=0, description="Project capital cost in USD, from the user. Never estimate it."
    )
    added_annual_enplanements: int | None = Field(
        None,
        gt=0,
        description="Extra passengers a year the project would carry, from the user. Never "
        "estimate it; the result gives reference points from the data to ask about.",
    )
    revenue_per_enplanement: float | None = Field(
        None, gt=0, description="USD; null = the airport's FAA Form 127 figure."
    )
    operating_margin: float | None = Field(
        None,
        gt=0,
        le=1,
        description="Share of revenue kept after operating costs, 0-1; null = the airport's "
        "Form 127 margin before depreciation.",
    )
    target_payback_years: float | None = Field(
        None,
        gt=0,
        description="Payback period in years the user wants, from the user. With capex, returns "
        "the added passengers a year needed to meet it. Never pick one yourself.",
    )


def _payback(args: PaybackScreenInput, ctx: ToolContext) -> PaybackScreen:
    code = _require_known(args.airport, ctx.table)
    result = payback_screen(
        code,
        ctx.table,
        capex_usd=args.capex_usd,
        added_annual_enplanements=args.added_annual_enplanements,
        revenue_per_enplanement=args.revenue_per_enplanement,
        operating_margin=args.operating_margin,
        target_payback_years=args.target_payback_years,
    )
    if result is None:  # pragma: no cover - _require_known already checked
        raise ToolError(f"{code} is not in the data snapshot")
    return result


# --- live_airport_status ----------------------------------------------------------------------


class LiveStatusInput(BaseModel):
    airports: list[AirportCode] = Field(min_length=1, max_length=10)


class LiveEvent(BaseModel):
    kind: str
    reason: str
    details: dict[str, str]


class LiveAirportStatus(BaseModel):
    airport: str
    events: list[LiveEvent]


class LiveStatusOutput(BaseModel):
    available: bool
    updated: str | None
    airports: list[LiveAirportStatus]
    note: str


def _live_status(args: LiveStatusInput, ctx: ToolContext) -> LiveStatusOutput:
    codes = list(dict.fromkeys(_code(a) for a in args.airports))
    try:
        report = ctx.fetch_status()
    except Exception as exc:  # network, HTTP or XML errors all degrade the same way
        log.warning("live status unavailable: %s", type(exc).__name__)
        return LiveStatusOutput(
            available=False,
            updated=None,
            airports=[],
            note="Live status unavailable: the FAA NAS Status service could not be reached.",
        )
    return LiveStatusOutput(
        available=True,
        updated=report.updated,
        airports=[
            LiveAirportStatus(
                airport=code,
                events=[
                    LiveEvent(kind=e.kind, reason=e.reason, details=dict(e.details))
                    for e in report.for_airport(code)
                ],
            )
            for code in codes
        ],
        note=(
            "Current FAA delay programs, ground stops and closures; an empty list means none "
            "reported. A single live snapshot says little about structural congestion and is "
            "never part of a score."
        ),
    )


# --- catalog ----------------------------------------------------------------------------------

TOOLS: list[Tool[Any]] = [
    Tool(
        name="resolve_airports",
        description=(
            "Map everyday names (city, airport name, abbreviation such as 'LA' or 'SF', or a "
            "code) to airport codes in the data. Use it first whenever the user names an "
            "airport by anything other than an exact code. Returns candidates ordered by "
            "passenger traffic and whether the name is ambiguous."
        ),
        input_model=ResolveAirportsInput,
        handler=_resolve,
    ),
    Tool(
        name="list_region_airports",
        description=(
            "List the airports in a US Census division or a set of states, busiest first, with "
            "passengers in the trailing twelve months. Use it to see which airports a region "
            "contains before discussing them. For a ranking, call rank_airports directly."
        ),
        input_model=ListRegionAirportsInput,
        handler=_list_region,
    ),
    Tool(
        name="airport_profile",
        description=(
            "All KPIs for one airport (traffic, growth, load factor, departures per runway, "
            "taxi-out, delays, fare premium) each with its percentile among US airports with "
            "100k+ passengers. Use it for 'tell me about X' and for follow-up questions on a "
            "single airport."
        ),
        input_model=AirportProfileInput,
        handler=_profile,
    ),
    Tool(
        name="rank_airports",
        description=(
            "Rank airports by the expansion-opportunity score (0-100): a weighted sum of KPI "
            "percentiles (growth 30%, utilisation 25%, scale 20%, pricing power 15%, airfield "
            "intensity 10% by default). Give airport codes, a region, or states. Returns per-"
            "airport score with each component's value, percentile and points, the weights, a "
            "robustness check (do the top 3 or their order change if any weight moves +/-10 "
            "points; how often each airport comes first; a near tie within 3 points), and "
            "airports excluded for having under 100k passengers. Each airport also carries a "
            "feasibility screen beside the score (it does not change it): feasibility_status "
            "(investigate_terminal_expansion, potential_airfield_constraint, weak_demand_signal, "
            "insufficient_evidence), the demand and airfield signals behind it, the investment "
            "implication and the due diligence it calls for, and, where sourced, its terminal "
            "gate count with passengers per gate (evidence only, never scored). Use for 'which "
            "airports are "
            "strong candidates for terminal expansion' questions."
        ),
        input_model=RankAirportsInput,
        handler=_rank,
    ),
    Tool(
        name="compare_congestion",
        description=(
            "Compare congestion between airports: taxi-out time, departure delay, share delayed "
            "15+ minutes, departures per runway and load factor, each with a national "
            "percentile, plus a 0-100 index (mean percentile; higher = more congested). Use "
            "for 'how congested is X' and 'compare X and Y congestion'."
        ),
        input_model=CompareCongestionInput,
        handler=_congestion,
    ),
    Tool(
        name="long_haul_share",
        description=(
            "Share of long-haul departures from one airport (default threshold 3,000 statute "
            "miles). Returns the all-departures share counted route by route from T-100 segment "
            "records (all carriers incl. cargo, domestic and international), the passenger-service "
            "share, a breakdown by population, the exact domestic share for reporting passenger "
            "carriers, and both common definitions. Without route data it falls back to a "
            "labelled estimate."
        ),
        input_model=LongHaulShareInput,
        handler=_long_haul,
    ),
    Tool(
        name="unmet_demand",
        description=(
            "Capacity pressure at one airport, the measurable proxy for 'unmet demand': the "
            "capacity headroom deficit (seats needed to carry observed passengers at a target "
            "load factor, default 85%, minus seats flown, summed over twelve months) and the "
            "equivalent departures, plus evidence (load factor, fare premium, taxi-out, delays, "
            "growth as national percentiles). Rejected demand itself is not observable. Use for "
            "'unmet demand at X and why'."
        ),
        input_model=UnmetDemandInput,
        handler=_unmet,
    ),
    Tool(
        name="payback_screen",
        description=(
            "Simple payback of a terminal investment at one airport from the user's own capex "
            "and added passengers a year, with the airport's revenue per enplanement and "
            "operating margin from its FAA Form 127 filing (overridable). Undiscounted, with a "
            "+/-20% range. If capex or added passengers are missing it returns 'needs' and "
            "reference points: ask the user for them, never invent them. At an airport with a "
            "sourced passenger or gate cap it returns no payback and the cap instead. Given capex "
            "and the user's target payback years instead of added passengers, it returns the "
            "added passengers a year required and their share of current traffic. Use for "
            "'most profitable', 'payback' or 'is it worth it' questions."
        ),
        input_model=PaybackScreenInput,
        handler=_payback,
    ),
    Tool(
        name="live_airport_status",
        description=(
            "Current FAA ground stops, ground delay programs, delays and closures for given "
            "airports (live call). Use only when the user asks about conditions right now. "
            "Returns available=false if the FAA service cannot be reached."
        ),
        input_model=LiveStatusInput,
        handler=_live_status,
    ),
]
