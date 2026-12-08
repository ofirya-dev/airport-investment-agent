"""Rebuild the data snapshot from the public sources: ``python -m airport_agent.data.refresh``."""

from __future__ import annotations

import logging
import sys
from datetime import date

from airport_agent.config import cache_dir, data_dir
from airport_agent.data.http import Fetcher
from airport_agent.data.snapshot import Loader, build, segment_loader


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    today = date.today()  # noqa: DTZ011 - the local date only selects which periods to fetch
    # One cache folder per day: re-runs the same day reuse downloads, later runs fetch fresh data.
    fetcher = Fetcher(cache_dir() / f"downloads-{today.isoformat()}", timeout=300)
    try:
        # --add-segments: add only the route-level T-100 table to the current snapshot.
        add = "--add-segments" in sys.argv[1:]
        loaders: list[Loader] | None = [segment_loader] if add else None
        manifest = build(data_dir() / "snapshot", fetcher, today=today, loaders=loaders, add=add)
    finally:
        fetcher.close()
    logging.getLogger(__name__).info("snapshot built at %s", manifest["built_at"])


if __name__ == "__main__":
    main()
