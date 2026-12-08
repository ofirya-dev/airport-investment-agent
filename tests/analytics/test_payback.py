"""Payback screen: the investor's inputs, the airport's filed revenue base, nothing invented."""

import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.payback import SENSITIVITY, payback_screen


def test_missing_inputs_are_asked_for_not_estimated(real_table: KpiTable) -> None:
    r = payback_screen("PWM", real_table)
    assert r is not None
    assert r.payback_years is None and r.annual_operating_cash_usd is None
    assert [n.split(":")[0] for n in r.needs] == ["capex_usd", "added_annual_enplanements"]
    # The data still offers its revenue base and reference points to ask about.
    assert r.revenue_per_enplanement == pytest.approx(27.03)
    assert r.reference.enplanements_t12m > 1_000_000


def test_payback_from_filed_revenue_and_margin(real_table: KpiTable) -> None:
    r = payback_screen("BOS", real_table, capex_usd=1.5e9, added_annual_enplanements=1_500_000)
    assert r is not None and r.needs == []
    assert r.revenue_per_enplanement is not None and r.operating_margin is not None
    assert r.annual_operating_cash_usd is not None and r.payback_years is not None
    # BOS FY2025 Form 127: $1,062,670,431 revenue, $520,417,507 operating cost before depreciation.
    assert r.operating_margin == pytest.approx(1 - 520_417_507 / 1_062_670_431, abs=1e-3)
    assert r.annual_operating_cash_usd == pytest.approx(
        1_500_000 * r.revenue_per_enplanement * r.operating_margin, rel=1e-3
    )
    assert r.payback_years == pytest.approx(1.5e9 / r.annual_operating_cash_usd, abs=0.05)
    fast, slow = r.payback_years_range or (0, 0)
    assert fast == pytest.approx(r.payback_years / (1 + SENSITIVITY) ** 2, abs=0.15)
    assert slow == pytest.approx(r.payback_years / (1 - SENSITIVITY) ** 2, abs=0.15)


def test_user_overrides_win_and_are_labelled(real_table: KpiTable) -> None:
    r = payback_screen(
        "PWM",
        real_table,
        capex_usd=100e6,
        added_annual_enplanements=200_000,
        revenue_per_enplanement=40.0,
        operating_margin=0.5,
    )
    assert r is not None
    assert (r.revenue_source, r.margin_source) == ("user", "user")
    assert r.payback_years == pytest.approx(100e6 / (200_000 * 40.0 * 0.5), abs=0.05)


def test_unknown_airport(real_table: KpiTable) -> None:
    assert payback_screen("ZZZ", real_table) is None


def test_capex_without_traffic_gets_a_labelled_growth_scenario(real_table: KpiTable) -> None:
    bos = payback_screen("BOS", real_table, capex_usd=1.5e9)
    assert bos is not None and bos.payback_years is None
    growth = bos.reference.passenger_growth_t12m
    if growth is not None and growth > 0:
        assert bos.scenarios[0].added_annual_enplanements == growth
        assert "growth" in bos.scenarios[0].label
    # PWM's passengers fell, so there is no growth scenario to offer.
    pwm = payback_screen("PWM", real_table, capex_usd=200e6)
    assert pwm is not None and pwm.scenarios == []


def test_a_break_even_airport_asks_for_a_margin_instead_of_a_huge_payback(
    real_table: KpiTable,
) -> None:
    # BGR's FY2025 filing leaves about 0.5% of revenue after operating costs.
    r = payback_screen("BGR", real_table, capex_usd=500e6, added_annual_enplanements=100_000)
    assert r is not None and r.payback_years is None and r.scenarios == []
    assert any(n.startswith("operating_margin: the filed margin") for n in r.needs)
    ok = payback_screen(
        "BGR", real_table, capex_usd=500e6, added_annual_enplanements=100_000, operating_margin=0.4
    )
    assert ok is not None and ok.payback_years is not None


@pytest.mark.parametrize(("airport", "cap"), [("SNA", "passenger cap"), ("DAL", "gate cap")])
def test_no_payback_where_a_sourced_cap_may_forbid_the_added_passengers(
    real_table: KpiTable, airport: str, cap: str
) -> None:
    r = payback_screen(airport, real_table, capex_usd=5e8, added_annual_enplanements=500_000)
    assert r is not None
    assert r.payback_years is None and r.payback_years_range is None and r.scenarios == []
    assert r.annual_operating_cash_usd is None
    assert r.not_computed_because and r.not_computed_because[0].startswith(cap)


def test_an_uncapped_airport_keeps_its_payback(real_table: KpiTable) -> None:
    r = payback_screen("BOS", real_table, capex_usd=5e8, added_annual_enplanements=500_000)
    assert r is not None and r.not_computed_because == [] and r.payback_years is not None


def test_target_payback_round_trips_to_the_required_passengers(real_table: KpiTable) -> None:
    r = payback_screen("PVD", real_table, capex_usd=200e6, target_payback_years=20)
    assert r is not None and r.required_added_annual_enplanements is not None
    assert r.needs == []  # the traffic figure is the output, so it is not asked for
    back = payback_screen(
        "PVD",
        real_table,
        capex_usd=200e6,
        added_annual_enplanements=r.required_added_annual_enplanements,
    )
    assert back is not None and back.payback_years == pytest.approx(20, abs=0.05)
    low, high = r.required_range or (0, 0)
    required = r.required_added_annual_enplanements
    assert low == pytest.approx(required / (1 + SENSITIVITY), abs=1)
    assert high == pytest.approx(required / (1 - SENSITIVITY), abs=1)


def test_same_capex_and_target_ask_far_more_of_a_small_airport(real_table: KpiTable) -> None:
    bos, pwm = (
        payback_screen(c, real_table, capex_usd=200e6, target_payback_years=20)
        for c in ("BOS", "PWM")
    )
    assert bos is not None and pwm is not None
    for r in (bos, pwm):
        assert r.required_added_annual_enplanements is not None
        assert r.revenue_per_enplanement is not None and r.operating_margin is not None
        assert r.required_added_annual_enplanements == pytest.approx(
            200e6 / (20 * r.revenue_per_enplanement * r.operating_margin), rel=1e-2
        )
        assert r.required_share_of_t12m == pytest.approx(
            r.required_added_annual_enplanements / r.reference.enplanements_t12m, abs=1e-3
        )
    assert bos.required_share_of_t12m is not None and pwm.required_share_of_t12m is not None
    assert bos.required_share_of_t12m < 0.05 < 0.5 < pwm.required_share_of_t12m


@pytest.mark.parametrize(
    ("airport", "margin", "why"),
    [("SNA", None, "cap"), ("BGR", None, "thin margin"), ("BGR", 0.4, "user margin")],
)
def test_target_refuses_where_the_payback_does(
    real_table: KpiTable, airport: str, margin: float | None, why: str
) -> None:
    r = payback_screen(
        airport, real_table, capex_usd=200e6, target_payback_years=20, operating_margin=margin
    )
    assert r is not None and r.target_payback_years == 20
    if why == "user margin":  # the user's margin unlocks the figure at a break-even airport
        assert r.required_added_annual_enplanements is not None
        return
    assert r.required_added_annual_enplanements is None and r.required_range is None
    assert r.required_share_of_t12m is None
    assert any(n.startswith("added_annual_enplanements") for n in r.needs)
    if why == "cap":
        assert r.not_computed_because[0].startswith("passenger cap")
    else:
        assert any(n.startswith("operating_margin: the filed margin") for n in r.needs)


def test_no_target_leaves_the_screen_as_it_was(real_table: KpiTable) -> None:
    with_target = payback_screen(
        "BOS", real_table, capex_usd=5e8, added_annual_enplanements=500_000, target_payback_years=20
    )
    without = payback_screen("BOS", real_table, capex_usd=5e8, added_annual_enplanements=500_000)
    assert with_target is not None and without is not None
    new = {
        "target_payback_years",
        "required_added_annual_enplanements",
        "required_range",
        "required_share_of_t12m",
    }
    assert all(getattr(without, f) is None for f in new)
    assert with_target.model_dump(exclude=new) == without.model_dump(exclude=new)


def test_target_must_be_positive(real_table: KpiTable) -> None:
    with pytest.raises(ValueError, match="greater than 0"):
        payback_screen("BOS", real_table, capex_usd=200e6, target_payback_years=0)
