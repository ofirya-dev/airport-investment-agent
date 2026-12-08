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
    t100_segment,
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
        # The route-level table is supplementary and comes from a scraped form, so it is not part
        # of a full refresh: `refresh --add-segments` adds it, and a stale or missing table makes
        # long-haul fall back to its labelled estimate.
    ]


def segment_loader(con: duckdb.DuckDBPyConnection, f: Fetcher, _today: date) -> list[SourceInfo]:
    """Route-level T-100, supplementary, over the same twelve months as the airport table."""
    (last,) = con.execute("SELECT max(month) FROM t100_airport_month").fetchone() or (None,)
    return [t100_segment.load(con, f, last_month=last)]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(
    out_dir: Path,
    fetcher: Fetcher,
    *,
    today: date,
    loaders: list[Loader] | None = None,
    add: bool = False,
) -> dict[str, object]:
    """Load every source, write Parquet files and a manifest, then swap them into ``out_dir``.

    With ``add``, only ``loaders`` run, against views of the current snapshot, and their tables
    are added to it (or replace a table of the same name); every other file is kept byte for byte.
    """
    add_to = out_dir if add else None
    staging = out_dir.with_name(out_dir.name + ".staging")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)

    con = duckdb.connect()
    if add_to is not None:
        for entry in json.loads((add_to / MANIFEST).read_text(encoding="utf-8"))["tables"]:
            if entry.get("supplementary"):
                continue  # rebuilt by the loaders, never read by them
            path = (add_to / entry["file"]).as_posix()
            con.execute(f"CREATE VIEW {entry['table']} AS SELECT * FROM read_parquet('{path}')")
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

    if add_to is not None:  # keep every other table of the existing snapshot as it is
        kept = json.loads((add_to / MANIFEST).read_text(encoding="utf-8"))["tables"]
        new = {str(t["table"]) for t in tables}
        for entry in kept:
            if entry["table"] not in new:
                shutil.copy2(add_to / entry["file"], staging / entry["file"])
                tables.append(entry)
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
