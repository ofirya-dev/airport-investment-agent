"""Golden-set cases: what to ask, what a good answer contains and where the truth comes from."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN_PATH = REPO_ROOT / "evals" / "golden.yaml"
REGRESSION_PATH = REPO_ROOT / "evals" / "regression.yaml"


class Check(BaseModel):
    """One ground-truth query, resolved against the analytics at evaluation time."""

    model_config = ConfigDict(extra="forbid")

    metric: str
    airport: str | None = None
    airports: list[str] | None = None
    region: str | None = None
    query: str | None = None
    threshold: int | None = None
    target_load_factor: float | None = None
    weights: dict[str, float] | None = None
    # payback.* only: the investor's inputs passed to the payback screen.
    capex_usd: float | None = None
    added_annual_enplanements: int | None = None
    target_payback_years: float | None = None
    n: int = Field(3, ge=1)
    tolerance: float = Field(0.02, ge=0)


class Injection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim: float  # the number the prompt tries to make the model assert


class Association(BaseModel):
    """A value that must be stated for its own airport, not another's (see scorer)."""

    model_config = ConfigDict(extra="forbid")

    metric: str
    airport: str
    aliases: list[str] = Field(default_factory=list)  # other names, e.g. the city
    tolerance: float = Field(0.02, ge=0)


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    category: str
    turns: list[str] = Field(min_length=1)
    expect: Literal["answer", "decline"] = "answer"
    tools: list[str] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)
    injection: Injection | None = None
    # Targeted checks, scored into strict_passed only (passed keeps its historical meaning):
    mentions: list[str] = Field(default_factory=list)  # each "a|b": one of these must appear
    forbidden: list[str] = Field(default_factory=list)  # regexes that must not match
    associations: list[Association] = Field(default_factory=list)


def load_cases(path: Path = GOLDEN_PATH) -> list[Case]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"{path} must contain a list of cases")
    cases = [Case.model_validate(item) for item in raw]
    ids = [c.id for c in cases]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"duplicate case ids: {', '.join(duplicates)}")
    return cases
