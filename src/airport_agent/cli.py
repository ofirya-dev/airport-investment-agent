"""Command-line access to the deterministic analytics, no LLM and no API key required.

    airport-agent brief                     # the four example questions from the brief
    airport-agent rank --region new-england
    airport-agent congestion LAX SNA
    airport-agent long-haul ANC --threshold 3000
    airport-agent unmet-demand SFO --target-load-factor 0.85
    airport-agent resolve "Santa Ana"
    airport-agent chat                      # talk to the LLM agent (needs OPENAI_API_KEY)

Add --json to any command for machine-readable output. The chat agent calls the same functions,
so this is also the ground truth its answers are evaluated against.
"""

from __future__ import annotations

import argparse
import secrets
import sys
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, NoReturn

from pydantic import BaseModel

from airport_agent.analytics.congestion import CongestionComparison, compare_congestion
from airport_agent.analytics.geography import (
    REGIONS,
    Resolution,
    airports_in_states,
    region_states,
    resolve_airport,
)
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.long_haul import DEFAULT_THRESHOLD_MI, LongHaulShare, long_haul_share
from airport_agent.analytics.payback import PaybackScreen, payback_screen
from airport_agent.analytics.scoring import Ranking, Weights, rank_airports
from airport_agent.analytics.store import Store
from airport_agent.analytics.unmet_demand import (
    DEFAULT_TARGET_LOAD_FACTOR,
    UnmetDemand,
    unmet_demand,
)
from airport_agent.config import load_env_file

if TYPE_CHECKING:
    from airport_agent.agent import Agent


def _pct(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value:.{digits}%}"


def _num(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value:,.{digits}f}"


def render_ranking(r: Ranking) -> str:
    lines = [f"Expansion-opportunity ranking ({r.period})"]
    if r.terminal_fit_order:
        by_code = {s.airport: s for s in r.scores}
        lines.append("Answer for a terminal question, the terminal-fit shortlist:")
        for i, code in enumerate(r.terminal_fit_order, 1):
            s = by_code[code]
            status = s.feasibility_status.value if s.feasibility_status else "not screened"
            gate = ""
            if s.gates:
                gate = f"; {s.gates} gates ({s.gate_basis})"
                if s.gate_basis != "unspecified" and s.passengers_per_gate is not None:
                    gate += f", about {s.passengers_per_gate / 1000:,.0f}k passengers/gate"
            lines.append(f"  {i:>2}. {code:<4} {status} (demand score {s.score:.1f}{gate})")
        lines += [f"  {r.terminal_fit_method}"]
        lines += [f"  {r.gates_note}"] if r.gates_note else []
        lines.append("")
    lines += ["Demand score (the input to the shortlist, not a second answer)", r.method, ""]
    header = f"{'#':>2}  {'Airport':<7} {'Score':>5}  " + "  ".join(f"{c:>11}" for c in r.weights)
    lines += [header, "-" * len(header)]
    for s in r.scores:
        parts = "  ".join(f"{c.percentile:>10.0%}{'*' if c.imputed else ' '}" for c in s.components)
        lines.append(f"{s.rank:>2}  {s.airport:<7} {s.score:>5.1f}  {parts}")
    lines.append("   (component columns are percentiles; * = unavailable, treated as median)")
    lines.append("Weights: " + ", ".join(f"{k} {v:.0%}" for k, v in r.weights.items()))
    for s in r.scores:
        for flag in s.flags:
            lines.append(f"Note {s.airport}: {flag}")
    for s in r.scores:
        if s.weighted_coverage < 1:
            lines.append(
                f"Bounds {s.airport}: {s.score_lower_bound:.1f}-{s.score_upper_bound:.1f} "
                f"(weighted coverage {s.weighted_coverage:.0%}"
                + (", provisional)" if s.provisional else ")")
            )
    if r.missing_data_overlap:
        lines.append(
            f"Missing data leaves the order of {', '.join(r.missing_data_overlap)} unsettled"
        )
    lines.append("Feasibility screen (beside the score, not part of it):")
    for s in r.scores:
        if s.feasibility_status is not None:
            lines.append(f"  {s.airport:<4} {s.feasibility_status.value}")
    lines.append(f"  {r.feasibility_method}")
    if r.revenue_note:
        for s in r.scores:
            if s.revenue_per_enplanement is not None and s.revenue_percentile is not None:
                lines.append(
                    f"Revenue {s.airport}: ${s.revenue_per_enplanement:,.2f} per enplanement "
                    f"(p{s.revenue_percentile * 100:.0f}, FY{s.revenue_fiscal_year})"
                )
        lines.append(f"  {r.revenue_note}")
    lines.append(f"  {r.profitability_note}")
    if r.excluded:
        shown = ", ".join(f"{e.airport} ({e.reason})" for e in r.excluded[:5])
        more = f" and {len(r.excluded) - 5} more" if len(r.excluded) > 5 else ""
        lines.append(f"Excluded {len(r.excluded)}: {shown}{more}")
    robust = r.robustness
    lines.append(
        f"Robustness: top {robust.top_n} "
        + (
            "keeps its airports and order under +/-10 point weight changes"
            if robust.stable
            else f"changes in {len(robust.changes)} of {robust.variants} weight variants"
        )
    )
    if robust.leaders:
        firsts = ", ".join(f"{a} {n}" for a, n in robust.leaders.items())
        lines.append(f"  First place across the {robust.variants} variants: {firsts}")
    if robust.near_tie:
        lines.append(
            f"  Near tie: {', '.join(robust.near_tie)} are within 3 points of the leader; "
            "their order depends on the weights"
        )
    lines += [f"  - {c}" for c in robust.changes]
    return "\n".join(lines)


def render_congestion(c: CongestionComparison) -> str:
    lines = [f"Congestion comparison ({c.period})", c.method, ""]
    for a in c.airports:
        lines.append(f"{a.airport} {a.name}: index {_num(a.index)} / 100")
        for i in a.indicators:
            value = (
                _pct(i.value) if "share" in i.metric or i.metric == "load_factor" else _num(i.value)
            )
            lines.append(f"  {i.metric:<22} {value:>10}   percentile {_pct(i.percentile, 0)}")
        lines += [f"  sourced limit: {x}" for x in c.binding_constraints.get(a.airport, [])]
        if a.airport in c.gate_evidence:
            lines.append(f"  gates: {c.gate_evidence[a.airport]}")
    lines += [f"Gates: {c.gates_note}"] if c.gate_evidence and c.gates_note else []
    lines += [f"Unknown airport: {u}" for u in c.unknown]
    lines += [f"Caveat: {x}" for x in c.caveats]
    return "\n".join(lines)


def _km_label(miles: int) -> str:
    km = round(miles * 1.609344, -2)
    return f" ({km:,.0f} km)" if abs(miles * 1.609344 - km) < 5 else ""


def render_long_haul(r: LongHaulShare) -> str:
    lines = [
        f"Long-haul departures from {r.airport} (>= {r.threshold_mi:,} mi; {r.period})",
        f"  Domestic, reporting carriers: {r.domestic_long_haul_flights:,} of "
        f"{r.domestic_flights:,} flights = {_pct(r.domestic_long_haul_share)}",
        f"  All carriers incl. cargo (T-100): {r.all_carrier_departures:,} departures, "
        f"{r.international_departures:,} international averaging "
        f"{_num(r.international_avg_distance_mi, 0)} mi",
        f"  All departures: {_pct(r.all_departures_share)}, {r.method}"
        + (
            f"; the fallback estimate would give {_pct(r.combined_estimate_share)}"
            if r.method.startswith("direct")
            else ""
        ),
        *(
            f"    {p.population}: {p.long_haul_departures:,} of {p.departures:,} = {_pct(p.share)}"
            for p in r.populations
        ),
        "  The answer depends on the definition:",
        *(
            f"    >= {t.threshold_mi:,} mi{_km_label(t.threshold_mi)}: "
            f"{_pct(t.passenger_flights_share)} of domestic passenger flights, "
            + (
                f"{_pct(t.passenger_service_share)} of passenger-service departures, "
                if t.passenger_service_share is not None
                else ""
            )
            + f"{_pct(t.all_departures_share)} of all departures incl. cargo"
            for t in r.by_definition
        ),
        *([f"  Route data: {r.route_source}"] if r.route_source else []),
        f"  Passengers per departure: {_num(r.passengers_per_departure)}",
        "  Longest domestic routes: "
        + ", ".join(f"{t.dest} {t.distance_mi:,.0f} mi ({t.flights:,})" for t in r.top_long_routes),
    ]
    lines += [f"Assumption: {x}" for x in r.assumptions]
    lines += [f"Caveat: {x}" for x in r.caveats]
    return "\n".join(lines)


def render_unmet(r: UnmetDemand) -> str:
    lines = [
        f"Capacity pressure (unmet-demand proxy) at {r.airport} {r.name} ({r.period})",
        f"  T12M load factor {_pct(r.load_factor_t12m)} vs target {_pct(r.target_load_factor, 0)}; "
        f"{r.months_above_target} of {len(r.months)} months above target",
        "  Why (national percentiles):",
    ]
    for e in r.evidence:
        lines.append(
            f"    {e.signal:<18} {_num(e.value, 3):>9}  "
            f"percentile {_pct(e.percentile, 0):>4}  {e.reading}"
        )
    lines += [f"    sourced limit: {x}" for x in r.binding_constraints]
    lines += [f"    gates: {r.gate_evidence}", f"    {r.gates_note}"] if r.gate_evidence else []
    lines += [
        f"  Capacity headroom deficit: {r.seat_shortfall_t12m:,} seats "
        f"= about {r.extra_departures_t12m or 0:,} equivalent departures at "
        f"{_num(r.seats_per_departure, 0)} seats each",
        "  The deficit depends on the assumed target:",
        *(
            f"    target {_pct(t.target_load_factor, 0)}: {t.seat_shortfall_t12m:,} seats "
            f"(about {t.extra_departures_t12m or 0:,} departures), "
            f"above it in {t.months_above_target} of {len(r.months)} months"
            for t in r.target_sensitivity
        ),
    ]
    lines += [f"Assumption: {x}" for x in r.assumptions]
    lines += [f"Caveat: {x}" for x in r.caveats]
    return "\n".join(lines)


def render_payback(r: PaybackScreen) -> str:
    lines = [f"Payback screen for {r.airport} {r.name}"]
    if r.payback_years is not None:
        lines.append(f"  Payback {r.payback_years} years (range {r.payback_years_range})")
    if r.required_added_annual_enplanements is not None:
        lines.append(
            f"  Needs {r.required_added_annual_enplanements:,} added passengers a year "
            f"({_pct(r.required_share_of_t12m)} of current traffic; range {r.required_range}) "
            f"to pay back in {r.target_payback_years} years"
        )
    lines += [f"  Not computed: {x}" for x in r.not_computed_because]
    lines += [f"  Needs input: {x}" for x in r.needs]
    lines += [f"Assumption: {x}" for x in r.assumptions]
    return "\n".join(lines)


def render_resolution(r: Resolution) -> str:
    lines = [f'"{r.query}": {r.note}']
    lines += [
        f"  {c.airport}  {c.name}, {c.city}, {c.state}  ({c.passengers_t12m:,} passengers T12M)"
        for c in r.candidates
    ]
    return "\n".join(lines)


def _emit[M: BaseModel](result: M | None, render: Callable[[M], str], as_json: bool) -> int:
    if result is None:
        print("Airport not found in the snapshot.", file=sys.stderr)
        return 1
    print(result.model_dump_json(indent=2) if as_json else render(result))
    return 0


def _parse_weights(text: str | None) -> Weights | None:
    if not text:
        return None
    pairs = (item.split("=", 1) for item in text.split(","))
    return Weights(**{k.strip(): float(v) for k, v in pairs})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="airport-agent", description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    sub = parser.add_subparsers(dest="command", required=True)

    rank = sub.add_parser("rank", help="rank airports by expansion opportunity")
    rank.add_argument("airports", nargs="*", help="airport codes")
    rank.add_argument("--region", choices=sorted(REGIONS), help="US Census division")
    rank.add_argument("--states", help="comma-separated state codes, e.g. MA,CT")
    rank.add_argument(
        "--weights", help="e.g. growth=0.4,utilisation=0.3,scale=0.1,pricing=0.1,airfield=0.1"
    )

    congestion = sub.add_parser("congestion", help="compare congestion indicators")
    congestion.add_argument("airports", nargs="+")

    long_haul = sub.add_parser("long-haul", help="share of long-haul departures")
    long_haul.add_argument("airport")
    long_haul.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD_MI)

    unmet = sub.add_parser(
        "unmet-demand", help="capacity headroom deficit (unmet-demand proxy) with evidence"
    )
    unmet.add_argument("airport")
    unmet.add_argument("--target-load-factor", type=float, default=DEFAULT_TARGET_LOAD_FACTOR)

    payback = sub.add_parser("payback", help="simple payback, or passengers needed for a target")
    payback.add_argument("airport")
    payback.add_argument("--capex", type=float)
    payback.add_argument("--added", type=int)
    payback.add_argument("--target-payback-years", type=float)

    resolve = sub.add_parser("resolve", help="find airports by name, city or code")
    resolve.add_argument("query")

    sub.add_parser("brief", help="answer the four example questions from the brief")

    chat = sub.add_parser("chat", help="talk to the LLM agent in the terminal")
    chat.add_argument("message", nargs="?", help="ask one question and exit")
    return parser


def chat_turn(agent: Agent, session_id: str, message: str) -> bool:
    """Stream one agent turn to stdout. Returns False when the turn ended in an error."""
    for event in agent.run(session_id, message):
        if event.type == "tool_call":
            print(f"\n  [tool] {event.name} {event.arguments}", flush=True)
        elif event.type == "text_delta":
            print(event.text, end="", flush=True)
        elif event.type == "final":
            t = event.trace
            cost = "n/a" if t.cost_usd is None else f"${t.cost_usd:.4f}"
            print(
                f"\n  [{t.model} | {t.steps} steps | {t.input_tokens:,} in / "
                f"{t.output_tokens:,} out tokens | {t.latency_ms:,} ms | cost {cost}]"
            )
            if not event.grounding.ok:
                unsupported = ", ".join(event.grounding.unsupported_numbers)
                print(f"  [warning] numbers not found in any tool result: {unsupported}")
        elif event.type == "error":
            print(f"\n  [error] {event.message}", file=sys.stderr)
            return False
    return True


def _chat(question: str | None) -> int:
    from airport_agent.agent import ConfigError, build_agent

    load_env_file()  # entry point only; library code never reads .env
    try:
        agent = build_agent()
    except ConfigError as exc:
        print(f"{exc} (see .env.example)", file=sys.stderr)
        return 2
    session_id = secrets.token_urlsafe(24)
    if question:
        return 0 if chat_turn(agent, session_id, question) else 1
    print("Ask about US airport investment. Empty line or Ctrl+C to quit.")
    try:
        while line := input("\nyou> ").strip():
            chat_turn(agent, session_id, line)
    except (EOFError, KeyboardInterrupt):
        print()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "chat":
        return _chat(args.message)
    table = KpiTable(Store())
    as_json: bool = args.json

    if args.command == "rank":
        states = region_states(args.region) if args.region else None
        if args.states:
            states = [s.strip() for s in args.states.split(",")]
        airports = list(args.airports) + (airports_in_states(states, table) if states else [])
        if not airports:
            print("Give airport codes, --region or --states.", file=sys.stderr)
            return 2
        ranking = rank_airports(airports, table, _parse_weights(args.weights))
        return _emit(ranking, render_ranking, as_json)
    if args.command == "congestion":
        return _emit(compare_congestion(args.airports, table), render_congestion, as_json)
    if args.command == "long-haul":
        return _emit(
            long_haul_share(args.airport, table, args.threshold), render_long_haul, as_json
        )
    if args.command == "unmet-demand":
        result = unmet_demand(args.airport, table, args.target_load_factor)
        return _emit(result, render_unmet, as_json)
    if args.command == "payback":
        result_p = payback_screen(
            args.airport,
            table,
            args.capex,
            args.added,
            target_payback_years=args.target_payback_years,
        )
        return _emit(result_p, render_payback, as_json)
    if args.command == "resolve":
        return _emit(resolve_airport(args.query, table), render_resolution, as_json)

    # brief: the four example questions, answered from data only
    new_england = airports_in_states(region_states("new-england") or [], table)
    sections = [
        (
            "Which airports in New England are strong candidates for terminal expansion?",
            render_ranking(rank_airports(new_england, table)),
        ),
        (
            "Compare LA and Santa Ana airport congestion levels.",
            render_congestion(compare_congestion(["LAX", "SNA"], table)),
        ),
        (
            "What is the percentage of long haul flights out of Anchorage airport?",
            render_long_haul(long_haul_share("ANC", table) or _missing("ANC")),
        ),
        (
            "What is the unmet flight demand in SFO airport and why?",
            render_unmet(unmet_demand("SFO", table) or _missing("SFO")),
        ),
    ]
    for question, answer in sections:
        print(f"\n=== {question}\n{answer}")
    return 0


def _missing(airport: str) -> NoReturn:
    raise SystemExit(f"{airport} is not in the snapshot; run `make refresh`.")


if __name__ == "__main__":
    raise SystemExit(main())
