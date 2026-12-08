"""Build the local data snapshot: one Parquet file per table plus a provenance manifest.

The agent and the scoring read only from the snapshot, never from the public APIs, so answers
are fast and reproducible: the same snapshot always gives the same numbers. Rebuilding is an
explicit batch step (``make refresh``). A failed build leaves the previous snapshot untouched.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

import duckdb

from airport_agent.config import data_dir
from airport_agent.data.http import Fetcher
from airport_agent.data.sources import (
    SourceInfo,
    airfare,
    cats,
    faa_boardings,
    ontime,
    ourairports,
    t100,
)

logger = logging.getLogger(__name__)

MANIFEST = "manifest.json"
Loader = Callable[[duckdb.DuckDBPyConnection, Fetcher, date], list[SourceInfo]]


def default_loaders() -> list[Loader]:
    return [
        lambda con, f, _today: [t100.load(con, f)],
        lambda con, f, today: [ontime.load(con, f, today=today)],
        lambda con, f, today: [airfare.load(con, f, today=today)],
        lambda con, f, today: [faa_boardings.load(con, f, today=today)],
        lambda con, f, _today: ourairports.load(con, f),
        # CATS has no download API: the regional CSV exports are committed in data/raw/cats.
        lambda con, _f, _today: [cats.load(con, data_dir() / "raw" / "cats")],
    ]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(
    out_dir: Path,
    fetcher: Fetcher,
    *,
    today: date,
    loaders: list[Loader] | None = None,
) -> dict[str, object]:
    """Load every source, write Parquet files and a manifest, then swap them into ``out_dir``."""
    staging = out_dir.with_name(out_dir.name + ".staging")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)

    con = duckdb.connect()
    tables: list[dict[str, object]] = []
    for loader in loaders or default_loaders():
        for info in loader(con, fetcher, today):
            target = staging / f"{info.table}.parquet"
            con.execute(
                f"COPY {info.table} TO '{target.as_posix()}' (FORMAT parquet, COMPRESSION zstd)"
            )
            (rows,) = con.execute(f"SELECT count(*) FROM {info.table}").fetchone() or (0,)
            logger.info("%s: %d rows, %s", info.table, rows, info.coverage)
            tables.append(
                {**asdict(info), "file": target.name, "rows": rows, "sha256": _sha256(target)}
            )
    con.close()

    manifest: dict[str, object] = {
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "tables": tables,
    }
    (staging / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    previous = out_dir.with_name(out_dir.name + ".previous")
    shutil.rmtree(previous, ignore_errors=True)
    if out_dir.exists():
        out_dir.rename(previous)
    staging.rename(out_dir)
    shutil.rmtree(previous, ignore_errors=True)
    return manifest
