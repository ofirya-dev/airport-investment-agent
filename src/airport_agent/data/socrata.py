"""Client for Socrata open-data portals (data.bts.gov, data.transportation.gov).

Queries use SoQL and are paged with a stable ``$order`` so pages never overlap or skip rows.
Results come back as CSV files that DuckDB reads directly.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

from airport_agent.data.http import Fetcher

# Name of an optional env var holding a Socrata app token (raises rate limits; never required).
APP_TOKEN_ENV = "SOCRATA_APP_TOKEN"  # noqa: S105 - a variable name, not a secret


def _data_rows(path: Path) -> int:
    with path.open(newline="", encoding="utf-8") as handle:
        return max(sum(1 for _ in csv.reader(handle)) - 1, 0)


def fetch_csv(
    fetcher: Fetcher,
    resource_url: str,
    *,
    select: str,
    order: str,
    where: str | None = None,
    page_size: int = 50_000,
    max_pages: int = 200,
) -> list[Path]:
    """Download every page of a SoQL query as CSV and return the files that hold rows."""
    token = os.environ.get(APP_TOKEN_ENV)
    headers = {"X-App-Token": token} if token else None
    pages: list[Path] = []
    for page in range(max_pages):
        params = {
            "$select": select,
            "$order": order,
            "$limit": str(page_size),
            "$offset": str(page * page_size),
        }
        if where:
            params["$where"] = where
        path = fetcher.download(resource_url, params, suffix=".csv", headers=headers)
        rows = _data_rows(path)
        if rows:
            pages.append(path)
        if rows < page_size:
            return pages
    raise RuntimeError(f"{resource_url}: more than {max_pages} pages; narrow the query")
