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
   - small whole numbers up to 12 without a unit (``top 3``, ``5 indicators``, list numbers),
     except counts of airfield facilities or carriers (``4 runways``, ``3 airlines``), which
     are checked;
   - numbers glued to letters, as in names (``T-100``, ``Q3``, ``B737``, ``I-95``).
3. Sign. A number is negative when written with a minus sign or next to a narrow set of
   decline words (``a decline of 5%``, ``fell 5%``, ``a 5% drop``); otherwise positive, except
   next to a comparison word (``5% below 2019``), where either sign matches. A decline written
   as plain growth does not match.
4. Evidence. Every number in the session's tool results, signed, including numbers inside their
   text ("at least 100,000 passengers"). A percentage in a tool's text is kept as a fraction
   (``85%`` -> 0.85). Numbers the user wrote are not evidence: an answer number found only in
   the user's messages is reported as user-supplied, not as verified.
5. Units. A percentage in the answer (``%``, ``percent``, ``pp``, or an ordinal percentile such
   as ``87th``) matches only a fraction in the evidence times 100 (0.817 -> 81.7%), so a count
   of 85 passengers does not support "85%". A plain number matches the evidence as is, or a
   fraction times 100 when written with decimals (a table column of percentages). Percentage
   points and relative percent changes are not told apart.
6. Matching uses the precision the answer displays: half a unit of the last shown digit (81.7
   matches 81.65 to 81.75). Trailing zeros of a whole number are treated as rounding (400
   matches 396), but that allowance is capped at 2% of the value, so round numbers cannot match
   anything.

Limitation: the evidence is a flat pool of numbers, so a number can match the right value for
the wrong airport, metric or period. Targeted evals cover the brief's comparisons.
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
RATIO_MAX = 10.0  # fractions (shares, growth, load factors) are at most this in absolute value
# Small counts followed by these nouns are facts about an airport, so they are checked.
_FACT_COUNT = re.compile(r"\s+(?:runways?|gates?|terminals?|airlines?|carriers?)\b", re.I)
# Narrow, tested decline wording around a number (see rule 3).
_DECLINE_BEFORE = re.compile(
    r"(?:\b(?:decline|decrease|drop|fall|reduction)\s+of|\b(?:fell|dropped|declined|"
    r"decreased|shrank|down)(?:\s+by)?)\s*$",
    re.I,
)
# After the number, one word may come between ("1.9% traffic decline").
_DECLINE_AFTER = re.compile(r"^\s*(?:[a-z-]+\s+)?(?:decline|decrease|drop|fall)\b", re.I)
# Comparison words ("5% below 2019", "81.7%, below the 85% target") do not say whether the value
# itself is negative, so such a number may match either sign.
_COMPARISON_AFTER = re.compile(r"^\s*,?\s*(?:below|lower|less|fewer|under)\b", re.I)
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
    (?P<ordinal>st|nd|rd|th)?
    (?P<unit>\s?(?:%|percentage\ points\b|percent\b|pp\b|thousand\b|million\b|billion\b|bn\b
                  |mn\b|[kKmMbB]\b))?
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class NumberMention:
    raw: str
    value: float  # signed, units applied (21M -> 21_000_000; 81.7% -> 81.7; fell 5% -> -5)
    tolerance: float
    ignored: bool
    percent: bool = False  # written as a percentage or ordinal percentile
    either_sign: bool = False  # next to a comparison word: may match a value of either sign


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


def _plain(window: str) -> str:
    """A window of text around a number with markdown emphasis removed (``**1.9%** decline``)."""
    return window.replace("*", "").replace("_", " ")


def extract_numbers(text: str) -> list[NumberMention]:
    """Every number in ``text``, with the ignore rules applied (see module docstring)."""
    masked = _DATE.sub(lambda m: "#" * len(m.group()), text)
    mentions = []
    for match in _NUMBER.finditer(masked):
        digits = match.group("num")
        unit = (match.group("unit") or "").strip().lower()
        scale = _SCALE.get(unit, 1.0)
        magnitude = abs(float(digits.replace(",", ""))) * scale
        has_unit = bool(unit)
        is_integer = "." not in digits
        start, end = match.span()
        negative = match.group("sign") in ("-", "\u2212") or bool(
            _DECLINE_BEFORE.search(_plain(masked[max(0, start - 34) : start]))
            or _DECLINE_AFTER.match(_plain(masked[end : end + 24]))
        )
        value = -magnitude if negative else magnitude
        either_sign = (
            not negative
            and match.group("sign") is None
            and bool(_COMPARISON_AFTER.match(_plain(masked[end : end + 24])))
        )
        percent = unit in ("%", "percent", "pp", "percentage points") or bool(
            match.group("ordinal")
        )
        fact_count = bool(_FACT_COUNT.match(_plain(masked[end : end + 24])))
        ignored = (
            _glued_to_letters(masked, start, end)
            or (
                not has_unit
                and is_integer
                and "," not in digits
                and YEAR_RANGE[0] <= value <= YEAR_RANGE[1]
            )
            or (
                not has_unit
                and is_integer
                and magnitude <= SMALL_COUNT_MAX
                and not fact_count
                and not match.group("ordinal")
            )
        )
        mentions.append(
            NumberMention(
                raw=text[start:end].strip(),
                value=value,
                tolerance=_tolerance(digits, scale, magnitude),
                ignored=ignored,
                percent=percent,
                either_sign=either_sign,
            )
        )
    return mentions


def evidence_numbers(evidence: Iterable[Any]) -> set[float]:
    """All numbers in tool results (values and numbers inside strings), signed; percentages in
    text as fractions. Only finite numbers that fit a float are kept."""
    found: set[float] = set()

    def visit(node: Any) -> None:
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, int | float):
            try:
                value = float(node)
            except OverflowError:
                return
            if math.isfinite(value):
                found.add(value)
        elif isinstance(node, str):
            found.update(m.value / 100 if m.percent else m.value for m in extract_numbers(node))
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


def _is_fraction(n: float) -> bool:
    return abs(n) <= RATIO_MAX and n != int(n)


class _Pool:
    """Evidence split by unit: numbers as written, and fractions shown as percentages."""

    def __init__(self, numbers: Iterable[float]) -> None:
        values = set(numbers)
        self.percents = sorted(n * 100 for n in values if _is_fraction(n))
        self.plain = sorted(values | {n * 100 for n in values if _is_fraction(n)})

    def supports(self, mention: NumberMention) -> bool:
        candidates = self.percents if mention.percent else self.plain
        if _supported(mention, candidates):
            return True
        if mention.either_sign:
            flipped = NumberMention(mention.raw, -mention.value, mention.tolerance, False)
            return _supported(flipped, candidates)
        return False


def user_numbers(messages: Iterable[str]) -> set[float]:
    """Numbers the user wrote, in the same units as tool evidence."""
    return evidence_numbers(list(messages))


def check_grounding(text: str, numbers: Iterable[float], user: Iterable[float] = ()) -> Grounding:
    """Flag numbers in ``text`` not among ``numbers`` (tool evidence, see ``evidence_numbers``).
    Numbers found only in ``user`` (the user's own messages) are listed as user-supplied: they
    pass, but are not shown as verified."""
    tools, given = _Pool(numbers), _Pool(user)
    checked = [m for m in extract_numbers(text) if not m.ignored]
    unverified = [m for m in checked if not tools.supports(m)]
    from_user = [m.raw for m in unverified if given.supports(m)]
    unsupported = [m.raw for m in unverified if not given.supports(m)]
    return Grounding(
        ok=not unsupported,
        unsupported_numbers=list(dict.fromkeys(unsupported)),
        checked_numbers=len(checked),
        user_supplied_numbers=list(dict.fromkeys(from_user)),
    )
