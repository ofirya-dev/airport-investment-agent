from __future__ import annotations

import pytest

from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.store import Store
from airport_agent.evals.golden import REPO_ROOT


@pytest.fixture(scope="session")
def real_table() -> KpiTable:
    """The committed data snapshot, which the golden set is written against."""
    return KpiTable(Store(REPO_ROOT / "data" / "snapshot"))
