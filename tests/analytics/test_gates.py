"""Terminal gate counts: sourced, dated, unknown when missing, and never in the score."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from airport_agent.analytics import gates
from airport_agent.analytics.congestion import compare_congestion
from airport_agent.analytics.geography import airports_in_states, region_states
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.scoring import Ranking, rank_airports
from airport_agent.analytics.store import Store
from airport_agent.analytics.unmet_demand import unmet_demand
from airport_agent.evals.golden import REPO_ROOT

HEADER = "airport,gates,basis,definition,effective,source_title,source_url,checked,limitations\n"


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    gates._by_airport.cache_clear()


@pytest.fixture(scope="module")
def table() -> KpiTable:
    return KpiTable(Store(REPO_ROOT / "data" / "snapshot"))


def _new_england(table: KpiTable) -> Ranking:
    return rank_airports(airports_in_states(region_states("new-england") or [], table), table)


def test_committed_rows_are_sourced_dated_and_unique() -> None:
    raw = gates.csv_path().read_bytes()
    assert b"\r\n" not in raw
    rows = gates.load()
    assert len({r.airport for r in rows}) == len(rows)
    for r in rows:
        assert r.source_url.scheme == "https"
        assert r.checked <= datetime.now(UTC).date()  # dated when the source was checked
        assert r.effective.strip() and r.definition.strip() and r.limitations.strip()


def test_invalid_gate_count_is_rejected(tmp_path: Path) -> None:
    p = tmp_path / "bad.csv"
    p.write_text(HEADER + "XYZ,0,contact,x,2026,T,https://example.gov/x,2026-12-08,none\n")
    with pytest.raises(ValueError, match="gates"):
        gates.load(p)


def test_passengers_per_gate_and_unlisted_airport_is_unknown() -> None:
    bos = gates.gates_for("bos")
    assert bos is not None and bos.gates == 105 and bos.basis == "contact"
    assert gates.passengers_per_gate(2_100_000, bos) == 20_000
    assert gates.gates_for("ORH") is None  # not checked, not zero
    assert gates.passengers_per_gate(2_100_000, None) is None
    assert gates.summary("ORH", 1_000) is None
    assert '"not checked"' in gates.COVERAGE_NOTE and "not measured" in gates.COVERAGE_NOTE


def test_evidence_reaches_rankings_congestion_and_unmet_demand(table: KpiTable) -> None:
    ranking = _new_england(table)
    by_code = {s.airport: s for s in ranking.scores}
    pwm = by_code["PWM"]
    assert pwm.gates == 14 and pwm.gate_basis == "all_passenger"
    assert pwm.passengers_per_gate == round(table.rows["PWM"].passengers_t12m / 14)
    assert pwm.gate_source and "checked 2026-12-08" in pwm.gate_source
    if "BTV" in by_code:
        assert by_code["BTV"].gates is None and by_code["BTV"].passengers_per_gate is None
    congestion = compare_congestion(["LAX", "SNA"], table)
    assert congestion.gate_evidence["SNA"].startswith("20 gates")
    sfo = unmet_demand("SFO", table)
    assert sfo is not None and sfo.gate_evidence and sfo.gate_evidence.startswith("101 gates")


def test_gate_data_changes_no_score_rank_status_or_order(
    table: KpiTable, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_gates = _new_england(table)
    monkeypatch.setattr(gates, "csv_path", lambda: tmp_path / "missing.csv")
    gates._by_airport.cache_clear()
    without = _new_england(table)

    def core(r: Ranking) -> list[tuple[object, ...]]:
        return [(s.airport, s.rank, s.score, s.feasibility_status) for s in r.scores]

    assert core(with_gates) == core(without)
    assert with_gates.terminal_fit_order == without.terminal_fit_order
    assert with_gates.robustness == without.robustness
    assert all(s.gates is None and s.passengers_per_gate is None for s in without.scores)
    assert any(s.gates is not None for s in with_gates.scores)
    assert compare_congestion(["LAX", "SNA"], table).gate_evidence == {}
