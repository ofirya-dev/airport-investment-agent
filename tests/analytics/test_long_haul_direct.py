"""Long-haul share counted route by route from T-100 segment records, and the labelled fallback.

ANC in the fixture: 9,000 departures a month (1,000 international), 2025-09..2026-08.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.long_haul import DIRECT, FALLBACK, long_haul_share
from airport_agent.analytics.store import Store
from airport_agent.data.http import Fetcher
from airport_agent.data.snapshot import MANIFEST, build
from airport_agent.data.sources import SourceInfo
from tests.conftest import _load_fixture, _months

# (dest, distance, domestic, class, departures a month): 9,000 a month in all, as in T-100.
ANC_SEGMENTS = [
    ("SEA", 1_448.0, True, "F", 4_000),  # passenger, short
    ("ORD", 2_846.0, True, "G", 2_000),  # cargo, long only at 2,485 mi
    ("XAT", 3_000.0, True, "P", 1_000),  # cargo, exactly at the threshold
    ("ATL", 3_417.0, True, "F", 500),  # passenger, long
    ("ENA", None, True, "F", 500),  # distance unknown
    ("NRT", 3_433.0, False, "G", 1_000),  # international cargo, long
]


def _segments(months: int = 12) -> list[tuple[object, ...]]:
    return [
        ("ANC", dest, month, dist, dom, cls, deps)
        for month in _months(date(2025, 9, 1), 12)[12 - months :]
        for dest, dist, dom, cls, deps in ANC_SEGMENTS
    ]


def _snapshot(root: Path, rows: list[tuple[object, ...]] | None) -> KpiTable:
    def load(con: duckdb.DuckDBPyConnection, f: Fetcher, today: date) -> list[SourceInfo]:
        infos = _load_fixture(con, f, today)
        if rows is None:
            return infos
        con.execute(
            "CREATE TABLE t100_segment_month (origin VARCHAR, dest VARCHAR, month DATE, "
            "distance_mi DOUBLE, domestic BOOLEAN, service_class VARCHAR, departures BIGINT)"
        )
        con.executemany("INSERT INTO t100_segment_month VALUES (?,?,?,?,?,?,?)", rows)
        seg = SourceInfo("t100_segment_month", "seg", "https://example.test", "file", "fixture")
        return [*infos, SourceInfo(**{**seg.__dict__, "supplementary": True})]

    out = root / "snapshot"
    build(out, Fetcher(root / "cache"), today=date(2026, 12, 6), loaders=[load])
    return KpiTable(Store(out))


def test_direct_share_is_departure_weighted_by_population(tmp_path: Path) -> None:
    result = long_haul_share("ANC", _snapshot(tmp_path, _segments()), threshold_mi=3_000)
    assert result is not None and result.method == DIRECT

    pops = {p.population: p for p in result.populations}
    # Known-distance departures 8,500 a month; long: XAT (at 3,000), ATL, NRT = 2,500.
    assert result.all_departures_share == pytest.approx(2_500 / 8_500)
    assert pops["all departures"].unknown_distance_departures == 500 * 12
    # Passenger service (F, L): 4,500 known, ATL 500 long. Cargo (G, P): 4,000, 2,000 long.
    assert result.passenger_service_share == pytest.approx(500 / 4_500)
    assert pops["cargo service (classes G, P)"].share == pytest.approx(2_000 / 4_000)
    assert pops["international"].share == 1.0
    # Reconciles with the airport-level T-100 table (108,000 departures, 12,000 international).
    assert pops["all departures"].airport_level_departures == pops["all departures"].departures
    assert pops["international"].departures == pops["international"].airport_level_departures
    at_2485 = next(t for t in result.by_definition if t.threshold_mi == 2_485)
    assert at_2485.method == DIRECT
    assert at_2485.all_departures_share == pytest.approx(4_500 / 8_500)  # ORD now counts
    # The old estimate stays labelled as one.
    assert result.combined_estimate_share != result.all_departures_share


@pytest.mark.parametrize(
    ("rows", "reason"),
    [(None, "not in the snapshot"), (_segments(months=9), "covers 9 of the 12 months")],
)
def test_missing_or_incomplete_route_table_falls_back_with_a_label(
    tmp_path: Path, table: KpiTable, rows: list[tuple[object, ...]] | None, reason: str
) -> None:
    result = long_haul_share("ANC", _snapshot(tmp_path, rows), threshold_mi=3_000)
    assert result is not None
    assert result.method == FALLBACK and result.populations == []
    assert result.fallback_reason is not None and reason in result.fallback_reason
    assert result.all_departures_share == result.combined_estimate_share
    assert all(t.method == FALLBACK for t in result.by_definition)
    assert any("estimate" in c and reason in c for c in result.caveats)
    baseline = long_haul_share("ANC", table, threshold_mi=3_000)
    assert baseline is not None
    assert result.combined_estimate_share == baseline.combined_estimate_share


def test_broken_route_file_does_not_break_the_snapshot(tmp_path: Path, table: KpiTable) -> None:
    broken = _snapshot(tmp_path, _segments())
    path = broken.store.snapshot_dir / "t100_segment_month.parquet"
    path.write_bytes(b"not parquet")
    manifest = json.loads((broken.store.snapshot_dir / MANIFEST).read_text(encoding="utf-8"))
    assert any(t.get("supplementary") for t in manifest["tables"])

    reloaded = KpiTable(Store(broken.store.snapshot_dir))  # loads despite the broken file
    result = long_haul_share("ANC", reloaded)
    assert result is not None and result.method == FALLBACK
    assert reloaded.get("ANC") == table.get("ANC")  # other analytics unchanged


def test_route_records_that_do_not_reconcile_fall_back_to_the_estimate() -> None:
    # PBI was recoded DJT in 2026-08: its route records cover one month of the airport-level
    # year, so a direct count would mislabel a partial period as twelve months.
    from airport_agent.evals.golden import REPO_ROOT

    real = KpiTable(Store(REPO_ROOT / "data" / "snapshot"))
    djt = long_haul_share("DJT", real)
    assert djt is not None and djt.method == FALLBACK
    assert djt.fallback_reason is not None and "route records cover" in djt.fallback_reason
    anc = long_haul_share("ANC", real)
    assert anc is not None and anc.method == DIRECT
