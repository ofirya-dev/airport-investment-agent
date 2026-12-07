"""Client for Socrata open-data portals (data.bts.gov, data.transportation.gov).

Queries use SoQL and are paged with a stable ``$order`` so pages never overlap or skip rows.
Results come back as CSV files that DuckDB reads directly.
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from airport_agent.data.http import Fetcher, FetchError

# Name of an optional env var holding a Socrata app token (raises rate limits; never required).
APP_TOKEN_ENV = "SOCRATA_APP_TOKEN"  # noqa: S105 - a variable name, not a secret


@dataclass(frozen=True)
class DatasetInfo:
    """What the portal says about a dataset: its own name, publisher and last data update."""

    name: str
    publisher: str
    updated: str | None  # YYYY-MM-DD


def dataset_info(fetcher: Fetcher, resource_url: str) -> DatasetInfo | None:
    """Read a dataset's metadata (``/api/views/<id>.json``); None if the portal does not answer.

    Never cached: the point is to record what the publisher says at refresh time.
    """
    parts = urlsplit(resource_url)
    view = Path(parts.path).stem  # /resource/r495-tyji.csv -> r495-tyji
    url = f"{parts.scheme}://{parts.netloc}/api/views/{view}.json"
    try:
        path = fetcher.download(url, suffix=".json", use_cache=False)
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (FetchError, ValueError):
        return None
    stamp = meta.get("rowsUpdatedAt")
    return DatasetInfo(
        name=str(meta.get("name") or "").strip(),
        publisher=str(meta.get("attribution") or "").strip(),
        updated=datetime.fromtimestamp(stamp, UTC).date().isoformat()
        if isinstance(stamp, int)
        else None,
    )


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
