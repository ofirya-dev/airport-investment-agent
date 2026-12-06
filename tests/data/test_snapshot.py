import json
from datetime import date
from pathlib import Path

import duckdb
import pytest

from airport_agent.data.http import Fetcher
from airport_agent.data.snapshot import MANIFEST, Loader, build
from airport_agent.data.sources import SourceInfo

TODAY = date(2026, 12, 6)


def table_loader(name: str, rows: int) -> Loader:
    def load(con: duckdb.DuckDBPyConnection, _f: Fetcher, _today: date) -> list[SourceInfo]:
        con.execute(f"CREATE TABLE {name} AS SELECT range AS n FROM range({rows})")
        return [SourceInfo(name, f"Title {name}", "https://example.test", "api", "2026-01")]

    return load


def parquet_rows(path: Path) -> int:
    row = duckdb.connect().execute(f"SELECT count(*) FROM '{path.as_posix()}'").fetchone()
    assert row is not None
    return int(row[0])


def failing_loader(_con: duckdb.DuckDBPyConnection, _f: Fetcher, _t: date) -> list[SourceInfo]:
    raise RuntimeError("source down")


def test_build_writes_parquet_and_manifest(tmp_path: Path) -> None:
    out = tmp_path / "snapshot"

    manifest = build(
        out,
        Fetcher(tmp_path / "cache"),
        today=TODAY,
        loaders=[table_loader("alpha", 3), table_loader("beta", 5)],
    )

    on_disk = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    assert on_disk == manifest
    tables = {t["table"]: t for t in on_disk["tables"]}
    assert tables["alpha"]["rows"] == 3
    assert tables["beta"]["kind"] == "api"
    assert len(str(tables["beta"]["sha256"])) == 64
    assert parquet_rows(out / "beta.parquet") == 5


def test_failed_build_keeps_previous_snapshot(tmp_path: Path) -> None:
    out = tmp_path / "snapshot"
    fetcher = Fetcher(tmp_path / "cache")
    build(out, fetcher, today=TODAY, loaders=[table_loader("alpha", 3)])

    with pytest.raises(RuntimeError, match="source down"):
        build(out, fetcher, today=TODAY, loaders=[table_loader("alpha", 9), failing_loader])

    assert parquet_rows(out / "alpha.parquet") == 3


def test_rebuild_replaces_tables_that_no_longer_exist(tmp_path: Path) -> None:
    out = tmp_path / "snapshot"
    fetcher = Fetcher(tmp_path / "cache")
    build(out, fetcher, today=TODAY, loaders=[table_loader("old", 1)])

    build(out, fetcher, today=TODAY, loaders=[table_loader("new", 1)])

    assert sorted(p.name for p in out.iterdir()) == [MANIFEST, "new.parquet"]
