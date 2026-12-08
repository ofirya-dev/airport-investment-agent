"""Revenue per enplanement: percentiles in the scoring universe and FAA-id resolution.

Values come from real FY2025 CATS rows (tests/data/fixtures/cats_form127_sample.csv); the
universe is the synthetic one in conftest (BOS, PVD, PWM, LAX, SNA, LGB, ANC, SFO). Sorted
revenue per enplanement in that universe: PWM 27.03, LGB 31.85, PVD 31.87, SNA 33.93,
BOS 48.69, SFO 50.78, LAX 54.35, ANC 62.51. An airport ties with itself, counting half.
"""

import shutil
from datetime import date
from pathlib import Path

import duckdb
import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.revenue import (
    Financials,
    compare_revenue,
    faa_loc_id,
    financials_by_airport,
)
from airport_agent.analytics.store import Store
from airport_agent.data.http import Fetcher
from airport_agent.data.snapshot import Loader, build
from airport_agent.data.sources import SourceInfo, cats

FIXTURE = Path(__file__).parents[1] / "data" / "fixtures" / "cats_form127_sample.csv"


def fixture_financials() -> dict[str, Financials]:
    out = {}
    for row in cats.parse(FIXTURE.read_text(encoding="utf-8")):
        r = dict(zip(cats.COLUMNS, row, strict=True))
        out[str(r["airport"])] = Financials.model_validate({**r, "faa_loc_id": r["airport"]})
    return out


def test_percentile_is_the_share_of_the_universe_below(table: KpiTable) -> None:
    result = compare_revenue(["BOS", "PWM", "ANC"], table, fixture_financials(), 2025)

    by_code = {a.airport: a for a in result.airports}
    assert by_code["BOS"].revenue_per_enplanement == pytest.approx(48.69)
    assert by_code["BOS"].percentile == pytest.approx(4.5 / 8)
    assert by_code["PWM"].percentile == pytest.approx(0.5 / 8)
    assert by_code["ANC"].percentile == pytest.approx(7.5 / 8)
    assert result.universe_size == 8
    assert result.universe_with_data == 8
    assert result.coverage == 1.0


def test_coverage_counts_only_universe_airports_with_a_value(table: KpiTable) -> None:
    financials = fixture_financials()
    del financials["LGB"]

    result = compare_revenue(["BOS", "LGB"], table, financials, 2025)

    bos, lgb = result.airports
    assert result.universe_with_data == 7
    assert result.coverage == pytest.approx(7 / 8, abs=1e-4)
    assert bos.percentile == pytest.approx(3.5 / 7, abs=1e-4)
    assert lgb.revenue_per_enplanement is None and lgb.percentile is None
    assert lgb.note is not None and "no FY2025 Form 127 filing" in lgb.note


def test_airports_outside_the_universe_are_flagged(table: KpiTable) -> None:
    financials = fixture_financials()
    financials["XSM"] = financials["BGR"]  # XSM is below the passenger threshold

    (xsm,) = compare_revenue(["xsm"], table, financials, 2025).airports

    assert xsm.airport == "XSM" and not xsm.in_universe
    assert xsm.note is not None and "outside the 100,000-passenger universe" in xsm.note


def test_result_carries_its_caveats_as_fields(table: KpiTable) -> None:
    result = compare_revenue(["BOS"], table, fixture_financials(), 2025)

    assert result.whole_airport_average is True
    assert result.terminal_specific is False
    assert result.forecast_or_payback is False
    assert any("not terminal-specific" in c for c in result.caveats)
    assert any("not a forecast" in c for c in result.caveats)
    assert "cats.airports.faa.gov" in result.source


@pytest.mark.parametrize(
    ("iata", "icao", "expected"),
    [("BOS", "KBOS", "BOS"), ("HHH", "KHXD", "HXD"), ("ANC", "PANC", "ANC"), ("XYZ", None, "XYZ")],
)
def test_faa_loc_id_comes_from_the_icao_code_in_the_contiguous_us(
    iata: str, icao: str | None, expected: str
) -> None:
    assert faa_loc_id(iata, icao) == expected


def _loaders(raw: Path) -> list[Loader]:
    def load_cats(con: duckdb.DuckDBPyConnection, _f: Fetcher, _t: date) -> list[SourceInfo]:
        return [cats.load(con, raw)]

    def load_airports(con: duckdb.DuckDBPyConnection, _f: Fetcher, _t: date) -> list[SourceInfo]:
        con.execute("CREATE TABLE airports (airport VARCHAR, icao VARCHAR)")
        con.executemany(
            "INSERT INTO airports VALUES (?, ?)",
            [("BOS", "KBOS"), ("HHH", "KHXD"), ("USA", "KJQF"), ("ANC", "PANC"), ("PVC", "KPVC")],
        )
        return [SourceInfo("airports", "airports", "https://example.test", "file", "fixture")]

    return [load_cats, load_airports]


def test_financials_are_keyed_by_the_iata_code_used_elsewhere(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    shutil.copy(FIXTURE, raw / "form127_fy2025_sample.csv")
    out = tmp_path / "snapshot"
    build(out, Fetcher(tmp_path / "cache"), today=date(2026, 12, 8), loaders=_loaders(raw))

    year, by_iata = financials_by_airport(Store(out))

    assert year == 2025
    assert by_iata["HHH"].faa_loc_id == "HXD"
    assert by_iata["USA"].faa_loc_id == "JQF"
    assert by_iata["ANC"].revenue_per_enplanement == pytest.approx(62.51)
    assert "HXD" not in by_iata  # claimed by HHH, so not listed twice
    assert by_iata["SFO"].faa_loc_id == "SFO"  # not in the airports table: kept by its own id
