"""Filesystem locations and settings shared across the package."""

from __future__ import annotations

import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    """Directory holding the committed data snapshot (override with AIRPORT_AGENT_DATA_DIR)."""
    return Path(os.environ.get("AIRPORT_AGENT_DATA_DIR", _REPO_ROOT / "data"))


def cache_dir() -> Path:
    """Directory for raw downloads, never committed (override with AIRPORT_AGENT_CACHE_DIR)."""
    return Path(os.environ.get("AIRPORT_AGENT_CACHE_DIR", _REPO_ROOT / ".cache"))
