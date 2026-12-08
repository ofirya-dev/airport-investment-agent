"""Tool registry: schemas the Responses API accepts, validation, and each tool over the fixture."""

from __future__ import annotations

import json
from typing import Any, get_args

import httpx
import pytest
from pydantic import BaseModel

from airport_agent.analytics.geography import REGIONS
from airport_agent.analytics.kpis import KpiTable
from airport_agent.data.faa_status import AirportEvent, StatusReport
from airport_agent.tools import (
    TOOLS,
    Tool,
    ToolContext,
    ToolRegistry,
    default_registry,
    strict_schema,
)
from airport_agent.tools.catalog import RegionName

EXPECTED_TOOLS = [
    "resolve_airports",
    "list_region_airports",
    "airport_profile",
    "rank_airports",
    "compare_congestion",
    "long_haul_share",
    "unmet_demand",
    "payback_screen",
    "live_airport_status",
]


def _status() -> StatusReport:
    return StatusReport(
        updated="Sat Dec 6 12:00:00 2026 GMT",
        events=[AirportEvent("SFO", "ground_delay_program", "low ceilings", {"avg": "45 min"})],
    )


@pytest.fixture
def registry(table: KpiTable) -> ToolRegistry:
    return default_registry(ToolContext(table=table, fetch_status=_status))


def _call(registry: ToolRegistry, name: str, **args: Any) -> dict[str, Any]:
    result = registry.call(name, json.dumps(args))
    assert result.ok, result.error
    assert result.content is not None
    return result.content


def _objects(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for child in node.values():
            found += _objects(child)
    elif isinstance(node, list):
        for child in node:
            found += _objects(child)
    return found


def test_registry_exposes_the_nine_contract_tools(registry: ToolRegistry) -> None:
    assert [t.name for t in registry.tools()] == EXPECTED_TOOLS
    assert all(len(t.description) > 80 for t in registry.tools())


def test_region_enum_matches_the_census_divisions() -> None:
    assert set(get_args(RegionName)) == set(REGIONS)


def test_every_schema_is_strict(registry: ToolRegistry) -> None:
    schemas = registry.openai_schemas()
    assert [s["name"] for s in schemas] == EXPECTED_TOOLS
    for schema in schemas:
        assert schema["type"] == "function"
        assert schema["strict"] is True, schema["name"]
        objects = _objects(schema["parameters"])
        assert objects
        for obj in objects:
            assert obj["additionalProperties"] is False
            assert sorted(obj["required"]) == sorted(obj["properties"])
        text = json.dumps(schema["parameters"])
        assert '"default"' not in text
        assert '"title"' not in text


def test_schema_with_a_non_null_default_falls_back_to_non_strict() -> None:
    class WithDefault(BaseModel):
        limit: int = 5

    schema, strict = strict_schema(WithDefault)
    assert strict is False
    assert schema["required"] == ["limit"]


def test_strict_null_arguments_mean_defaults(registry: ToolRegistry) -> None:
    content = _call(registry, "long_haul_share", airport="anc", threshold_mi=None)
    assert content["airport"] == "ANC"
    assert content["threshold_mi"] == 3000


def test_invalid_arguments_return_an_error_not_an_exception(registry: ToolRegistry) -> None:
    bad_json = registry.call("airport_profile", "{not json")
    assert not bad_json.ok and bad_json.error and "invalid arguments" in bad_json.error

    bad_code = registry.call("airport_profile", json.dumps({"airport": "TOOLONG"}))
    assert not bad_code.ok and bad_code.error and "airport" in bad_code.error

    unknown = registry.call("no_such_tool", "{}")
    assert not unknown.ok and unknown.error and "unknown tool" in unknown.error


def test_unknown_airport_is_a_clear_error(registry: ToolRegistry) -> None:
    result = registry.call("unmet_demand", json.dumps({"airport": "ZZZ"}))
    assert not result.ok
    assert result.error is not None and "resolve_airports" in result.error


def test_a_crashing_tool_is_contained(table: KpiTable) -> None:
    class Empty(BaseModel):
        pass

    def boom(_args: Empty, _ctx: ToolContext) -> BaseModel:
        raise RuntimeError("secret internals")

    registry = ToolRegistry(
        [Tool("boom", "always fails", Empty, boom)], ToolContext(table, _status)
    )
    result = registry.call("boom", "{}")
    assert not result.ok
    assert result.error == "boom failed with an internal error"


def test_duplicate_tool_names_are_rejected(table: KpiTable) -> None:
    with pytest.raises(ValueError, match="duplicate"):
        ToolRegistry([TOOLS[0], TOOLS[0]], ToolContext(table, _status))


def test_resolve_airports_maps_everyday_names(registry: ToolRegistry) -> None:
    content = _call(registry, "resolve_airports", queries=["LA", "Santa Ana"])
    first = [r["candidates"][0]["airport"] for r in content["resolutions"]]
    assert first == ["LAX", "SNA"]


def test_list_region_airports_applies_the_scoring_floor(registry: ToolRegistry) -> None:
    content = _call(registry, "list_region_airports", region="new-england")
    assert content["states"] == REGIONS["new-england"]
    assert [a["airport"] for a in content["airports"]] == ["BOS", "PVD", "PWM"]  # not XSM
    everything = _call(registry, "list_region_airports", states=["ma"], min_passengers=0)
    assert [a["airport"] for a in everything["airports"]] == ["BOS", "XSM"]


def test_list_region_airports_needs_a_region_or_states(registry: ToolRegistry) -> None:
    result = registry.call("list_region_airports", "{}")
    assert not result.ok and result.error == "give a region or at least one state code"


def test_airport_profile_reports_values_and_percentiles(registry: ToolRegistry) -> None:
    content = _call(registry, "airport_profile", airport="SFO")
    metrics = {m["metric"]: m for m in content["metrics"]}
    assert metrics["passengers_t12m"]["value"] == 10 * 2_000_000 + 2 * 2_300_000
    assert 0 <= metrics["load_factor"]["percentile"] <= 1
    assert content["in_scoring_universe"] is True
    assert "T-100" in content["period"]


def test_rank_airports_by_region_truncates_exclusions(registry: ToolRegistry) -> None:
    content = _call(registry, "rank_airports", region="new-england", top_n=2)
    assert [s["airport"] for s in content["scores"]] == ["BOS", "PWM"]  # top 2 of 3
    assert content["ranked_total"] == 3
    assert content["excluded_count"] == 1
    assert content["excluded_sample"][0]["airport"] == "XSM"
    assert content["assumptions"] and content["period"] and content["method"]


def test_rank_airports_accepts_weights_and_codes(registry: ToolRegistry) -> None:
    weights = {"growth": 1, "utilisation": 0, "scale": 0, "pricing": 0, "airfield": None}
    content = _call(registry, "rank_airports", airports=["bos", "pwm", "pvd"], weights=weights)
    assert content["scores"][0]["airport"] == "PWM"  # fastest growth
    assert content["weights"]["growth"] > content["weights"]["airfield"] > 0


def test_rank_airports_needs_something_to_rank(registry: ToolRegistry) -> None:
    result = registry.call("rank_airports", json.dumps({"airports": None, "region": None}))
    assert not result.ok


def test_compare_congestion_and_long_haul(registry: ToolRegistry) -> None:
    congestion = _call(registry, "compare_congestion", airports=["LAX", "SNA"])
    assert [a["airport"] for a in congestion["airports"]] == ["LAX", "SNA"]
    assert congestion["caveats"]
    long_haul = _call(registry, "long_haul_share", airport="ANC", threshold_mi=5000)
    assert long_haul["threshold_mi"] == 5000
    assert long_haul["assumptions"]


def test_unmet_demand_uses_the_default_target(registry: ToolRegistry) -> None:
    content = _call(registry, "unmet_demand", airport="SFO", target_load_factor=None)
    assert content["target_load_factor"] == 0.85
    assert len(content["months"]) == 12
    out_of_range = registry.call(
        "unmet_demand", json.dumps({"airport": "SFO", "target_load_factor": 2})
    )
    assert not out_of_range.ok


def test_live_status_filters_to_requested_airports(registry: ToolRegistry) -> None:
    content = _call(registry, "live_airport_status", airports=["sfo", "BOS"])
    assert content["available"] is True
    by_airport = {a["airport"]: a["events"] for a in content["airports"]}
    assert by_airport["SFO"][0]["kind"] == "ground_delay_program"
    assert by_airport["BOS"] == []


def test_live_status_degrades_when_the_feed_is_down(table: KpiTable) -> None:
    def down() -> StatusReport:
        raise httpx.ConnectError("unreachable")

    registry = default_registry(ToolContext(table=table, fetch_status=down))
    content = _call(registry, "live_airport_status", airports=["SFO"])
    assert content["available"] is False
    assert "unavailable" in content["note"].lower()


def test_model_text_is_compact_and_rounded(registry: ToolRegistry) -> None:
    result = registry.call("airport_profile", json.dumps({"airport": "SFO"}))
    text = result.model_text()
    assert ", " not in text[:50] and ": " not in text[:50]
    values = [m["value"] for m in json.loads(text)["metrics"] if isinstance(m["value"], float)]
    assert all(round(v, 4) == v for v in values)
    error = registry.call("airport_profile", "{}").model_text()
    assert json.loads(error)["ok"] is False


def test_payback_asks_for_what_the_data_cannot_supply(registry: ToolRegistry) -> None:
    out = _call(registry, "payback_screen", airport="BOS")
    assert out["payback_years"] is None
    assert any(n.startswith("capex_usd") for n in out["needs"])
