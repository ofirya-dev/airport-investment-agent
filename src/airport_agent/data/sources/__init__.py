"""One module per public source. Each loads its data into a DuckDB table and describes itself."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class SourceInfo:
    """Provenance recorded in the snapshot manifest for every table."""

    table: str
    title: str
    url: str
    kind: Literal["api", "file"]
    coverage: str
