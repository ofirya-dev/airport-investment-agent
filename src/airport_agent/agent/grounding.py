"""Deterministic check that every number in an answer came from the tools.

Rules, each covered by a unit test:

1. Extraction. A number is digits with optional thousands commas and decimals, an optional
   leading ``$`` or sign, and an optional unit: ``%``/``percent``/``pp`` (percent), ``k``/
   ``thousand``, ``M``/``m``/``million``, ``B``/``bn``/``billion``. Ordinal endings (``87th``)
   are dropped and the number kept. At most 15 digits before and 10 after the decimal point;
   longer digit runs are not read as numbers (they cannot be data, and they would overflow).
2. Ignored, never flagged:
   - dates written as ``YYYY-MM`` or ``YYYY-MM-DD`` (data periods);
   - plain years, 1900-2100, written without commas, decimals or a unit;
   - small whole numbers up to 12 without a unit (``top 3``, ``5 indicators``, list numbers);
   - numbers glued to letters, as in names (``T-100``, ``Q3``, ``B737``, ``I-95``).
3. Evidence. Every number in the session's tool results (including numbers inside their text,
   such as "at least 100,000 passengers"), and every number the user wrote, is a candidate,
   as is, times 100 and divided by 100 (a fraction 0.817 may be written as 81.7%, and a
   percentage in a tool's text as a fraction).
4. Matching uses absolute values (a decline may be written without its minus sign) and the
   precision the answer displays: half a unit of the last shown digit (81.7 matches 81.65 to
   81.75). Trailing zeros of a whole number are treated as rounding (400 matches 396), but that
   allowance is capped at 2% of the value, so round numbers cannot match anything.
"""

from __future__ import annotations

import bisect
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from airport_agent.agent.events import Grounding

SMALL_COUNT_MAX = 12
YEAR_RANGE = (1900, 2100)
ROUNDING_CAP = 0.02

_SCALE = {
    "k": 1e3,
    "thousand": 1e3,
    "m": 1e6,
    "mn": 1e6,
    "million": 1e6,
    "b": 1e9,
    "bn": 1e9,
    "billion": 1e9,
}
MAX_EXPONENT = 300  # keeps 10.0**n finite whatever the input

_DATE = re.compile(r"\b(?:19|20)\d{2}-\d{2}(?:-\d{2})?\b")
# Digit runs are bounded (15 integer and 10 decimal digits, as floats hold), and a number must
# not continue with more digits, so absurdly long digit strings are not numbers at all.
_NUMBER = re.compile(
    r"""
    (?<![\w.,])                      # not inside a word or another number
    (?P<sign>[-+\u2212])?
    \$?
    (?P<num>\d{1,3}(?:,\d{3}){1,4}(?:\.\d{1,10})?|\d{1,15}(?:\.\d{1,10})?|\.\d{1,10})
    (?![\d,.]\d)(?!\d)
    (?:st|nd|rd|th)?
    (?P<unit>\s?(?:%|percentage\ points\b|percent\b|pp\b|thousand\b|million\b|billion\b|bn\b
                  |mn\b|[kKmMbB]\b))?
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class NumberMention:
    raw: str
    value: float  # absolute value, units applied (21M -> 21_000_000; 81.7% -> 81.7)
    tolerance: float
    ignored: bool


def _glued_to_letters(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 2) : start]
    after = text[end : end + 1]
    if before[-1:].isalpha() or (before[-1:] == "-" and before[:1].isalpha()):
        return True
    return after.isalpha()


def _tolerance(digits: str, scale: float, value: float) -> float:
    if "." in digits:
        decimals = min(len(digits.split(".")[1]), MAX_EXPONENT)
        return 0.5 * 10.0**-decimals * scale
    plain = digits.replace(",", "")
    zeros = len(plain) - len(plain.rstrip("0")) if plain.strip("0") else 0
    zeros = min(zeros, MAX_EXPONENT)
    exact = 0.5 * scale
    rounded = 0.5 * 10.0**zeros * scale
    return max(exact, min(rounded, ROUNDING_CAP * value))


def extract_numbers(text: str) -> list[NumberMention]:
    """Every number in ``text``, with the ignore rules applied (see module docstring)."""
    masked = _DATE.sub(lambda m: "#" * len(m.group()), text)
    mentions = []
    for match in _NUMBER.finditer(masked):
        digits = match.group("num")
        unit = (match.group("unit") or "").strip().lower()
        scale = _SCALE.get(unit, 1.0)
        value = abs(float(digits.replace(",", ""))) * scale
        has_unit = bool(unit)
        is_integer = "." not in digits
        start, end = match.span()
        ignored = (
            _glued_to_letters(masked, start, end)
            or (
                not has_unit
                and is_integer
                and "," not in digits
                and YEAR_RANGE[0] <= value <= YEAR_RANGE[1]
            )
            or (not has_unit and is_integer and value <= SMALL_COUNT_MAX)
        )
        mentions.append(
            NumberMention(
                raw=text[start:end].strip(),
                value=value,
                tolerance=_tolerance(digits, scale, value),
                ignored=ignored,
            )
        )
    return mentions


def evidence_numbers(evidence: Iterable[Any]) -> set[float]:
    """All numbers in tool results or user text (values and numbers inside strings), absolute
    values. Only finite numbers that fit a float are kept."""
    found: set[float] = set()

    def visit(node: Any) -> None:
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, int | float):
            try:
                value = abs(float(node))
            except OverflowError:
                return
            if math.isfinite(value):
                found.add(value)
        elif isinstance(node, str):
            found.update(m.value for m in extract_numbers(node))
        elif isinstance(node, dict):
            for child in node.values():
                visit(child)
        elif isinstance(node, list | tuple):
            for child in node:
                visit(child)

    for item in evidence:
        visit(item)
    return found


def _supported(mention: NumberMention, candidates: list[float]) -> bool:
    """Is any candidate within the mention's tolerance? ``candidates`` must be sorted."""
    slack = mention.tolerance + 1e-9 * max(1.0, mention.value)
    i = bisect.bisect_left(candidates, mention.value - slack)
    return i < len(candidates) and candidates[i] <= mention.value + slack


def check_grounding(text: str, numbers: Iterable[float]) -> Grounding:
    """Flag numbers in ``text`` not among ``numbers`` (see ``evidence_numbers``)."""
    pool = set(numbers)
    candidates = sorted({*pool, *(n * 100 for n in pool), *(n / 100 for n in pool)})
    checked = [m for m in extract_numbers(text) if not m.ignored]
    unsupported = list(dict.fromkeys(m.raw for m in checked if not _supported(m, candidates)))
    return Grounding(
        ok=not unsupported, unsupported_numbers=unsupported, checked_numbers=len(checked)
    )
