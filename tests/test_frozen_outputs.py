"""The investment logic's outputs for the brief's questions are frozen.

Supplementary data (route-level traffic, gate counts) may add fields beside these results; it must
never change a score, a rank, a feasibility status, the terminal-fit order, the congestion index,
the unmet-demand deficit or a payback. The expected values are committed in
tests/fixtures/frozen_outputs.json; regenerate them only for an intended methodology change:

    uv run python -m tests.test_frozen_outputs
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from airport_agent.analytics.congestion import compare_congestion
from airport_agent.analytics.geography import airports_in_states, region_states
from airport_agent.analytics.kpis import KpiTable
from airport_agent.analytics.payback import payback_screen
from airport_agent.analytics.scoring import rank_airports
from airport_agent.analytics.store import Store
from airport_agent.analytics.unmet_demand import unmet_demand
from airport_agent.evals.golden import REPO_ROOT

EXPECTED = Path(__file__).parent / "fixtures" / "frozen_outputs.json"
PAYBACK_INPUTS = [
    ("PWM", 2e8, 300_000),
    ("BOS", 5e8, 500_000),
    ("SNA", 5e8, 500_000),
    ("DAL", 5e8, 500_000),
    ("BGR", 1e8, 50_000),
]


def frozen() -> dict[str, Any]:
    table = KpiTable(Store(REPO_ROOT / "data" / "snapshot"))
    new_england = airports_in_states(region_states("new-england") or [], table)
    ranking = rank_airports(new_england, table)
    congestion = compare_congestion(["LAX", "SNA"], table)
    sfo = unmet_demand("SFO", table)
    assert sfo is not None
    paybacks = {}
    for code, capex, added in PAYBACK_INPUTS:
        p = payback_screen(code, table, capex_usd=capex, added_annual_enplanements=added)
        assert p is not None
        paybacks[code] = {
            "payback_years": p.payback_years,
            "payback_years_range": p.payback_years_range,
            "annual_operating_cash_usd": p.annual_operating_cash_usd,
            "needs": p.needs,
            "capped": bool(p.not_computed_because),
        }
    return {
        "ranking": [
            {
                "airport": s.airport,
                "rank": s.rank,
                "score": s.score,
                "components": [(c.name, c.percentile, c.imputed) for c in s.components],
                "feasibility_status": s.feasibility_status.value if s.feasibility_status else None,
            }
            for s in ranking.scores
        ],
        "terminal_fit_order": ranking.terminal_fit_order,
        "near_tie": ranking.robustness.near_tie,
        "congestion": {a.airport: a.index for a in congestion.airports},
        "sfo": {
            "seat_shortfall_t12m": sfo.seat_shortfall_t12m,
            "months_above_target": sfo.months_above_target,
            "target_sensitivity": [
                (t.target_load_factor, t.seat_shortfall_t12m) for t in sfo.target_sensitivity
            ],
        },
        "payback": paybacks,
    }


def _normalise(value: Any) -> Any:
    return json.loads(json.dumps(value))


def test_investment_outputs_are_unchanged() -> None:
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    assert _normalise(frozen()) == expected


if __name__ == "__main__":
    EXPECTED.write_text(json.dumps(_normalise(frozen()), indent=2) + "\n", encoding="utf-8")
