"""Find numbers in free text and decide whether one stands for a known value.

Deliberately simple and transparent. Rules:
- Thousands separators, decimals, "%"/"percent" and the scale words thousand/million/billion
  (or k/M) are understood: "67,382", "4.9%", "1.2 million".
- Digits glued to letters are identifiers, not quantities: "T-100", "B737", "Q3", "3rd".
- A number written with d decimals is taken to mean anything that rounds to it, so "5%" matches
  0.049 and "66" matches 65.7. On top of that a relative tolerance (default 2%) applies.
- Fractions and percentages are interchangeable: "81.7%" and "0.817" both match 0.8165.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from pydantic import BaseModel

_NUMBER = re.compile(
    r"(?<![\w.,])"  # not inside a word or another number: B737, 1.2.3
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?P<pct>\s?(?:%|percent\b|per cent\b|percentage points?\b))?"
    r"(?:\s(?P<scale>thousand|million|billion)\b|(?P<abbr>bn|[kKmM])\b)?",
    re.IGNORECASE,
)
_SCALES = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9}


class Number(BaseModel):
    raw: str
    value: float
    half_unit: float  # half of the last written digit: the rounding the writer may have done
    percent: bool
    decimals: int


def extract_numbers(text: str) -> list[Number]:
    found: list[Number] = []
    for match in _NUMBER.finditer(text):
        start, end = match.span()
        if re.search(r"[A-Za-z]-$", text[max(0, start - 2) : start]):
            continue  # T-100: part of a name
        if text[end : end + 1].isalpha():
            continue  # 3rd, 737MAX: an ordinal or identifier
        digits = match.group("num").replace(",", "")
        decimals = len(digits.partition(".")[2])
        scale = _SCALES.get((match.group("scale") or match.group("abbr") or "").lower(), 1.0)
        found.append(
            Number(
                raw=match.group(0),
                value=float(digits) * scale,
                half_unit=0.5 * 10**-decimals * scale,
                percent=bool(match.group("pct")),
                decimals=decimals,
            )
        )
    return found


ROUNDING_CAP = 0.05


def matches(number: Number, expected: float, tolerance: float = 0.02) -> bool:
    """True if the written number plausibly reports `expected` (sign is ignored)."""
    target = abs(expected)
    candidates: list[tuple[float, float]] = []
    if number.percent:
        candidates.append((number.value / 100, number.half_unit / 100))
        candidates.append((number.value, number.half_unit))  # a share already on a 0-100 scale
    else:
        if target > 1.0 or number.decimals > 0:
            # A bare integer like "1" must not stand for a fraction such as 0.82.
            candidates.append((number.value, number.half_unit))
        if target <= 1.0 and number.value > 1.0:
            candidates.append((number.value / 100, number.half_unit / 100))  # "87th percentile"
    slack = tolerance * target + 1e-9
    # Rounding earns slack only up to ROUNDING_CAP of the target: "1 million" must not stand for
    # 850,127 just because it was written with one significant figure.
    cap = ROUNDING_CAP * target
    return any(
        abs(value - target) <= max(slack, min(half, cap)) + 1e-12 for value, half in candidates
    )


def matches_any(number: Number, pool: Iterable[float], tolerance: float = 0.02) -> bool:
    return any(matches(number, value, tolerance) for value in pool)


def is_incidental(number: Number, prompt_numbers: list[Number]) -> bool:
    """Numbers that carry no claim: years, small counts, list markers and echoes of the prompt."""
    if not number.percent and number.decimals == 0:
        if 1900 <= number.value <= 2100:
            return True
        if number.value <= 10:
            return True
    return any(abs(p.value - number.value) < 1e-9 for p in prompt_numbers)
