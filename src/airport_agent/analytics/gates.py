"""Terminal gate counts, from a sourced table: supporting evidence only, never in the score.

Each row of data/reference/terminal_gates.csv is a gate count read from the airport operator's own
publication (financial report, bond official statement, master plan, airport page) or an FAA
document, with its scope, date and source. An airport missing from it was not checked: its gate
count is unknown, never zero and never spare capacity. Gate data does not change any score, rank,
feasibility status, terminal-fit order or payback.
"""

from __future__ import annotations

import csv
import logging
from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from airport_agent.config import data_dir

log = logging.getLogger(__name__)

RELATIVE_PATH = Path("reference") / "terminal_gates.csv"

# contact: gates with a jet bridge; all_passenger: every passenger gate incl. ground-loaded or
# commuter gates; unspecified: the source does not say, so it is compared with nothing.
Basis = Literal["contact", "all_passenger", "unspecified"]

COVERAGE_NOTE = (
    "Gate counts are supporting evidence only and do not change the score, rank, feasibility "
    "status, terminal-fit order or payback. Passengers per gate = T-100 passengers (enplanements) "
    "in the trailing twelve months / the sourced gate count: throughput per gate, not measured "
    "gate utilisation, terminal capacity or an expansion requirement. Compare it only between "
    "airports with the same gate basis (contact gates vs all passenger gates; 'unspecified' is "
    'not comparable). An airport without a sourced count is "not checked", never zero.'
)


class GateCount(BaseModel):
    """One sourced gate count for one airport."""

    model_config = ConfigDict(frozen=True)

    airport: str  # IATA code
    gates: int = Field(gt=0)
    basis: Basis
    definition: str
    effective: str  # date or period as the source states it
    source_title: str
    source_url: HttpUrl
    checked: date
    limitations: str


def csv_path() -> Path:
    return data_dir() / RELATIVE_PATH


def load(path: Path | None = None) -> list[GateCount]:
    """Read and validate every row of the table (the default path is under the data dir)."""
    with (path or csv_path()).open(encoding="utf-8", newline="") as f:
        return [GateCount.model_validate(row) for row in csv.DictReader(f)]


@cache
def _by_airport(path: Path) -> dict[str, GateCount]:
    # A data directory without the table (e.g. a test snapshot) has nothing checked. Gate counts
    # are evidence only, so a damaged file is logged and ignored rather than failing the tools.
    if not path.exists():
        return {}
    try:
        return {g.airport.upper(): g for g in load(path)}
    except (OSError, ValueError) as exc:
        log.warning("terminal gate table not loaded: %s", type(exc).__name__)
        return {}


def gates_for(airport: str) -> GateCount | None:
    """The sourced gate count for one airport (IATA code, any case); None means not checked."""
    return _by_airport(csv_path()).get(airport.strip().upper())


def passengers_per_gate(passengers_t12m: int, gates: GateCount | None) -> float | None:
    """T12M enplanements per sourced gate; None when the gate count is not known."""
    return round(passengers_t12m / gates.gates) if gates else None


def summary(airport: str, passengers_t12m: int | None = None) -> str | None:
    """One evidence line for tool output, or None when the airport was not checked."""
    g = gates_for(airport)
    if g is None:
        return None
    ppg = None if passengers_t12m is None else passengers_per_gate(passengers_t12m, g)
    per_gate = "" if ppg is None else f"; {ppg:,.0f} T12M passengers per gate"
    return (
        f"{g.gates} gates ({g.basis} basis: {g.definition}) {g.effective}{per_gate}. "
        f"Limitations: {g.limitations} (source: {g.source_url}, checked {g.checked})"
    )
