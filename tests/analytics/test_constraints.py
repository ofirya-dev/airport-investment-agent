"""Binding constraints: the committed table is well-formed, sourced, and looked up by IATA code."""

from datetime import date
from pathlib import Path

import pytest

from airport_agent.analytics import constraints
from airport_agent.analytics.constraints import (
    COVERAGE_NOTE,
    BindingConstraint,
    constraints_for,
    csv_path,
    load,
)

OFFICIAL_HOSTS = (
    "www.faa.gov",
    "www.federalregister.gov",
    "www.govinfo.gov",
    "www.ocair.com",
    "files.ocair.com",
    "longbeach.gov",
    "www.san.org",
)


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    constraints._by_airport.cache_clear()


def test_committed_table_loads_and_is_lf_utf8() -> None:
    raw = csv_path().read_bytes()
    assert b"\r\n" not in raw
    raw.decode("utf-8")
    rows = load()
    assert rows
    assert all(isinstance(r, BindingConstraint) for r in rows)


def test_every_row_is_sourced_from_an_official_host_and_checked() -> None:
    for r in load():
        assert r.source_url.host in OFFICIAL_HOSTS, r
        assert r.source_url.scheme == "https"
        assert r.checked == date(2026, 12, 8)
        assert r.detail.strip() and r.source_title.strip() and r.effective.strip()
        assert len(r.airport) == 3 and r.airport.isupper()


def test_no_duplicate_rows() -> None:
    keys = [(r.airport, r.kind, r.detail) for r in load()]
    assert len(keys) == len(set(keys))


def test_lookup_known_airports() -> None:
    sna = {c.kind for c in constraints_for("sna")}
    assert {"passenger_cap", "curfew"} <= sna
    assert [c.limits for c in constraints_for("DAL")] == ["gates"]
    assert "20" in constraints_for("DAL")[0].detail
    dca = {c.kind for c in constraints_for(" DCA ")}
    assert {"slot_controlled", "perimeter_rule"} <= dca
    assert any("1,250" in c.detail for c in constraints_for("DCA"))


def test_slot_and_facilitated_sets() -> None:
    rows = load()
    slot = {r.airport for r in rows if r.kind == "slot_controlled"}
    level2 = {r.airport for r in rows if r.kind == "schedule_facilitated"}
    assert slot == {"JFK", "LGA", "DCA"}
    assert level2 == {"EWR", "ORD", "LAX", "SFO"}


def test_unlisted_airport_is_empty_and_note_says_not_checked() -> None:
    assert constraints_for("PWM") == []
    assert '"not checked"' in COVERAGE_NOTE
    assert "unconstrained" in COVERAGE_NOTE


def test_loader_reads_data_dir_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ref = tmp_path / "reference"
    ref.mkdir()
    (ref / "binding_constraints.csv").write_text(
        "airport,kind,limits,detail,effective,source_title,source_url,checked\n"
        "XYZ,curfew,hours,No departures 23:00-06:00.,2026,Test,https://example.gov/x,2026-12-08\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AIRPORT_AGENT_DATA_DIR", str(tmp_path))
    [row] = constraints_for("xyz")
    assert row.kind == "curfew"
    assert constraints_for("SNA") == []


def test_bad_kind_is_rejected(tmp_path: Path) -> None:
    p = tmp_path / "bad.csv"
    p.write_text(
        "airport,kind,limits,detail,effective,source_title,source_url,checked\n"
        "XYZ,noise,hours,x,2026,Test,https://example.gov/x,2026-12-08\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="kind"):
        load(p)


def test_constraints_reach_the_brief_answers() -> None:
    from airport_agent.analytics.congestion import compare_congestion
    from airport_agent.analytics.kpis import KpiTable
    from airport_agent.analytics.store import Store
    from airport_agent.analytics.unmet_demand import unmet_demand
    from airport_agent.evals.golden import REPO_ROOT

    table = KpiTable(Store(REPO_ROOT / "data" / "snapshot"))
    congestion = compare_congestion(["LAX", "SNA"], table)
    assert any(line.startswith("passenger cap:") for line in congestion.binding_constraints["SNA"])
    assert "not checked" in congestion.constraints_note
    sfo = unmet_demand("SFO", table, 0.85)
    assert sfo is not None
    assert any(line.startswith("schedule facilitated:") for line in sfo.binding_constraints)
