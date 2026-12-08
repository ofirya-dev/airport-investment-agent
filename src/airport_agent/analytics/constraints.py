"""Legal and regulatory limits on capacity at US commercial airports, from a sourced table.

Each row of data/reference/binding_constraints.csv is one limit written into a statute, a
federal regulation, an FAA order or designation, a local ordinance or a court-confirmed
settlement agreement, with the official page it was read from and the date it was checked.
The table is short on purpose: a limit that could not be confirmed from such a source is left
out, so an airport missing from it has not been checked, not cleared.
"""

from __future__ import annotations

import csv
from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, HttpUrl

from airport_agent.config import data_dir

RELATIVE_PATH = Path("reference") / "binding_constraints.csv"

COVERAGE_NOTE = (
    "This table lists only the binding legal or regulatory capacity limits that were confirmed "
    "from an official source (FAA, Federal Register, US Code or CFR, or the airport operator, "
    "county or city). It is not a complete survey: an airport that is not listed is "
    '"not checked", never "unconstrained".'
)

Kind = Literal[
    "slot_controlled",
    "schedule_facilitated",
    "perimeter_rule",
    "passenger_cap",
    "gate_cap",
    "operations_cap",
    "curfew",
]
Limits = Literal["flights", "passengers", "gates", "hours", "routes"]


class BindingConstraint(BaseModel):
    """One sourced limit on an airport's capacity."""

    model_config = ConfigDict(frozen=True)

    airport: str  # IATA code
    kind: Kind
    limits: Limits
    detail: str
    effective: str  # date or period as the source states it
    source_title: str
    source_url: HttpUrl
    checked: date


def csv_path() -> Path:
    return data_dir() / RELATIVE_PATH


def load(path: Path | None = None) -> list[BindingConstraint]:
    """Read and validate every row of the table (the default path is under the data dir)."""
    with (path or csv_path()).open(encoding="utf-8", newline="") as f:
        return [BindingConstraint.model_validate(row) for row in csv.DictReader(f)]


@cache
def _by_airport(path: Path) -> dict[str, tuple[BindingConstraint, ...]]:
    # A data directory without the table (e.g. a test snapshot) has nothing checked.
    if not path.exists():
        return {}
    out: dict[str, list[BindingConstraint]] = {}
    for c in load(path):
        out.setdefault(c.airport, []).append(c)
    return {k: tuple(v) for k, v in out.items()}


# Limits on passengers or gates cap what a terminal can add; limits on flights cap how many
# more passengers can arrive, which a terminal alone does not change.
TERMINAL_CAP_KINDS = frozenset({"passenger_cap", "gate_cap"})
FLIGHT_CAP_KINDS = frozenset({"slot_controlled", "operations_cap"})


def summaries(airport: str) -> list[str]:
    """One line per sourced limit, for tool output: kind, the fact, and where it is from."""
    return [
        f"{c.kind.replace('_', ' ')}: {c.detail} (source: {c.source_url}, checked {c.checked})"
        for c in constraints_for(airport)
    ]


def constraints_for(airport: str) -> list[BindingConstraint]:
    """The sourced limits for one airport (IATA code, any case); empty means not checked."""
    return list(_by_airport(csv_path()).get(airport.strip().upper(), ()))
