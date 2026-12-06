"""Filesystem locations and settings shared across the package."""

from __future__ import annotations

import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


def load_env_file(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from the repository's .env into os.environ, if the file exists.

    Variables already set in the environment win, so a deployment's real environment is never
    overridden by a local file. Values are never logged.
    """
    env_file = path or _REPO_ROOT / ".env"
    if not env_file.is_file():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and value and key not in os.environ:
            os.environ[key] = value


def data_dir() -> Path:
    """Directory holding the committed data snapshot (override with AIRPORT_AGENT_DATA_DIR)."""
    return Path(os.environ.get("AIRPORT_AGENT_DATA_DIR", _REPO_ROOT / "data"))


def cache_dir() -> Path:
    """Directory for raw downloads, never committed (override with AIRPORT_AGENT_CACHE_DIR)."""
    return Path(os.environ.get("AIRPORT_AGENT_CACHE_DIR", _REPO_ROOT / ".cache"))


def threads_db() -> Path:
    """SQLite file holding conversations (override with THREADS_DB). Its folder is created."""
    path = Path(os.environ.get("THREADS_DB") or cache_dir() / "threads.sqlite")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path
