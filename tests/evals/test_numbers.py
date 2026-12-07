from __future__ import annotations

import pytest

from airport_agent.evals.numbers import extract_numbers, is_incidental, matches, matches_any


def _values(text: str) -> list[tuple[float, bool]]:
    return [(n.value, n.percent) for n in extract_numbers(text)]


def test_extracts_separators_decimals_percent_and_scale() -> None:
    text = "4.9% of 20,199 flights; 1.2 million passengers, 5k seats and 18 percent delayed"
    assert _values(text) == [
        (4.9, True),
        (20_199.0, False),
        (1_200_000.0, False),
        (5_000.0, False),
        (18.0, True),
    ]


@pytest.mark.parametrize("text", ["T-100 data", "a B737 jet", "the 3rd airport", "Q3 results"])
def test_identifiers_and_ordinals_are_not_quantities(text: str) -> None:
    assert extract_numbers(text) == []


def test_ranges_give_both_ends() -> None:
    assert _values("15-20%") == [(15.0, False), (20.0, True)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("4.9%", 0.04901),  # percent vs fraction
        ("5%", 0.04901),  # rounded to the nearest percent
        ("0.82", 0.8165),  # fraction written as fraction
        ("81.7%", 0.8165),
        ("67,382", 67_382),
        ("about 67,000", 67_382),  # within 2%
        ("1.2 million", 1_176_000),  # rounding within the 5% cap
        ("0.85 million", 850_127),
        ("66", 65.7),  # rounded score
        ("65.7", 65.7),
        ("87th", 0.87),  # dropped: ordinal, so never matches
    ],
)
def test_matching_handles_rounding_and_scale(text: str, expected: float) -> None:
    numbers = extract_numbers(text)
    assert any(matches(n, expected) for n in numbers) == (text != "87th")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1", 0.82),  # a bare integer is not a fraction
        ("7%", 0.04901),
        ("60,000", 67_382),
        ("70.1", 65.7),
        ("1 million", 850_127),  # one significant figure is not a report of 850,127
        ("2 million", 1_850_000),
    ],
)
def test_matching_rejects_wrong_values(text: str, expected: float) -> None:
    assert not matches(extract_numbers(text)[0], expected)


def test_matching_ignores_sign() -> None:
    assert matches(extract_numbers("1.2%")[0], -0.012)


def test_matches_any_pool() -> None:
    n = extract_numbers("18.5%")[0]
    assert matches_any(n, [3.0, 0.1853])
    assert not matches_any(n, [])


def test_incidental_numbers() -> None:
    prompt = extract_numbers("use 2,500 miles")
    years, small, echo, real = extract_numbers("2025 3 2,500 64.0")
    assert is_incidental(years, prompt)
    assert is_incidental(small, prompt)
    assert is_incidental(echo, prompt)
    assert not is_incidental(real, prompt)
