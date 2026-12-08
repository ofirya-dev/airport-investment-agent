"""FAA CATS Form 127 parsing, against rows recorded from the real FY2025 CSV exports."""

import shutil
from datetime import date
from pathlib import Path

import duckdb
import pytest

from airport_agent.data.sources import cats

FIXTURE = Path(__file__).parent / "fixtures" / "cats_form127_sample.csv"


def rows_by_airport() -> dict[str, dict[str, object]]:
    rows = cats.parse(FIXTURE.read_text(encoding="utf-8"))
    return {str(r[0]): dict(zip(cats.COLUMNS, r, strict=True)) for r in rows}


def raw_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "cats"
    folder.mkdir()
    shutil.copy(FIXTURE, folder / "form127_fy2025_sample.csv")
    return folder


def test_parse_reads_the_filing_totals_as_published() -> None:
    bos = rows_by_airport()["BOS"]  # the CATS report page shows the same figures for BOS FY2025

    assert bos["fiscal_year"] == 2025
    assert bos["fiscal_year_end"] == date(2025, 6, 30)
    assert bos["operating_revenue_usd"] == 1_062_670_431
    assert bos["aeronautical_revenue_usd"] == 588_806_740
    assert bos["non_aeronautical_revenue_usd"] == 473_863_691
    assert bos["enplanements"] == 21_823_395
    assert bos["airline_cost_per_enplanement"] == pytest.approx(23.50)


def test_revenue_per_enplanement_is_operating_revenue_over_enplanements() -> None:
    bos = rows_by_airport()["BOS"]
    assert bos["revenue_per_enplanement"] == pytest.approx(1_062_670_431 / 21_823_395, abs=0.005)


def test_zero_enplanements_give_no_per_enplanement_figure() -> None:
    pvc = rows_by_airport()["PVC"]
    assert pvc["enplanements"] == 0
    assert pvc["revenue_per_enplanement"] is None


def test_year_only_fiscal_year_end_is_kept_as_unknown_date() -> None:
    jqf = rows_by_airport()["JQF"]
    assert jqf["fiscal_year_end"] is None
    assert jqf["date_filed"] == date(2025, 10, 14)


@pytest.mark.parametrize(
    ("cell", "expected"),
    [("$1,234", 1234.0), ("($2,779,648)", -2_779_648.0), ("-", None), ("", None), ("$3.44", 3.44)],
)
def test_amounts_handle_dollars_negatives_and_blanks(cell: str, expected: float | None) -> None:
    assert cats._amount(cell) == expected


def test_load_creates_the_table_and_describes_the_source(tmp_path: Path) -> None:
    con = duckdb.connect()

    info = cats.load(con, raw_dir(tmp_path))

    assert info.table == cats.TABLE
    assert info.kind == "file"
    assert info.coverage.startswith("FY2025")
    assert info.updated == "2026-08-10"  # the latest filing date in the sample (PWM)
    row = con.execute(
        f"SELECT revenue_per_enplanement FROM {cats.TABLE} WHERE airport = 'PWM'"
    ).fetchone()
    assert row is not None and row[0] == pytest.approx(27.03)
    assert con.execute(f"SELECT count(*) FROM {cats.TABLE}").fetchone() == (12,)


def test_load_rejects_an_airport_exported_twice(tmp_path: Path) -> None:
    folder = raw_dir(tmp_path)
    shutil.copy(FIXTURE, folder / "form127_fy2025_again.csv")

    with pytest.raises(ValueError, match="appears in two exports"):
        cats.load(duckdb.connect(), folder)


def test_load_without_exports_fails_loudly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        cats.load(duckdb.connect(), tmp_path)
