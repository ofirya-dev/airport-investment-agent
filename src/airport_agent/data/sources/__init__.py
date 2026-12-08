"""One module per public source. Each loads its data into a DuckDB table and describes itself."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class SourceInfo:
    """Provenance recorded in the snapshot manifest for every table."""

    table: str
    title: str  # the publisher's own name for the dataset, as on its page
    url: str
    kind: Literal["api", "file"]
    coverage: str  # the periods this snapshot uses: the latest published, back to where we start
    publisher: str = ""
    updated: str | None = None  # YYYY-MM-DD the publisher last changed the data, when it says
    supplementary: bool = False  # optional: a missing or broken file must not stop the load
