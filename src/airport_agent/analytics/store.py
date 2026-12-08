"""Read-only access to the data snapshot through DuckDB views over the Parquet files."""

from __future__ import annotations

import json
import threading
from datetime import date
from pathlib import Path
from typing import Any

import duckdb

from airport_agent.config import data_dir
from airport_agent.data.snapshot import MANIFEST


class SnapshotMissingError(FileNotFoundError):
    """The snapshot directory or its manifest does not exist; run `make refresh`."""


class Store:
    """One in-memory DuckDB connection with a view per snapshot table.

    DuckDB connections are not safe to share across threads, so each query runs on a cursor
    created under a lock; the views are defined once on the parent connection.
    """

    def __init__(self, snapshot_dir: Path | None = None) -> None:
        self.snapshot_dir = snapshot_dir or data_dir() / "snapshot"
        manifest_path = self.snapshot_dir / MANIFEST
        if not manifest_path.exists():
            raise SnapshotMissingError(f"no snapshot at {self.snapshot_dir}; run `make refresh`")
        self.manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
        self._con = duckdb.connect()
        self._lock = threading.Lock()
        self.tables: set[str] = set()
        for table in self.manifest["tables"]:
            path = (self.snapshot_dir / table["file"]).as_posix()
            try:
                self._con.execute(
                    f"CREATE VIEW {table['table']} AS SELECT * FROM read_parquet('{path}')"
                )
            except duckdb.Error:
                if not table.get("supplementary"):
                    raise
                continue  # optional data: analytics that use it fall back, the rest are unchanged
            self.tables.add(table["table"])

    def query(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        """Run a read query and return rows as dictionaries."""
        with self._lock:
            cursor = self._con.cursor()
        try:
            result = cursor.execute(sql, params or [])
            columns = [d[0] for d in result.description or []]
            return [dict(zip(columns, row, strict=True)) for row in result.fetchall()]
        finally:
            cursor.close()

    def scalar(self, sql: str, params: list[Any] | None = None) -> Any:
        rows = self.query(sql, params)
        return next(iter(rows[0].values())) if rows else None

    def source(self, table: str) -> dict[str, Any]:
        """Manifest entry (title, url, coverage, ...) for a table."""
        return next(t for t in self.manifest["tables"] if t["table"] == table)

    def latest_month(self, table: str) -> date:
        value = self.scalar(f"SELECT max(month) FROM {table}")
        if not isinstance(value, date):
            raise ValueError(f"{table} has no month column data")
        return value
