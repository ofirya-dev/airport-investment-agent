from pathlib import Path

import httpx
import pytest
import respx

from airport_agent.data.faa_status import STATUS_URL, fetch_status, parse_status

FIXTURE = (Path(__file__).parent / "fixtures" / "faa_status.xml").read_bytes()


def test_parse_status_reads_every_section() -> None:
    report = parse_status(FIXTURE)

    assert report.updated == "Sun Dec 6 16:52:58 2026 GMT"
    kinds = {event.kind for event in report.events}
    assert kinds == {"ground_stop", "ground_delay_program", "delay", "closure"}


def test_parse_status_keeps_program_details() -> None:
    report = parse_status(FIXTURE)

    (san_gdp,) = [e for e in report.for_airport("san") if e.kind == "ground_delay_program"]
    assert san_gdp.reason == "airport volume"
    assert san_gdp.details == {"avg": "36 minutes", "max": "1 hour and 12 minutes"}
    (iah,) = report.for_airport("IAH")
    assert iah.details["departure_min"] == "16 minutes"
    assert iah.details["departure_trend"] == "Increasing"


def test_parse_status_rejects_entity_expansion() -> None:
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
    with pytest.raises(Exception, match=r"(?i)entit"):
        parse_status(bomb)


@respx.mock
def test_fetch_status_raises_on_http_error() -> None:
    respx.get(STATUS_URL).mock(return_value=httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        fetch_status()


@respx.mock
def test_fetch_status_parses_live_response() -> None:
    respx.get(STATUS_URL).mock(return_value=httpx.Response(200, content=FIXTURE))
    assert fetch_status().for_airport("DEN")[0].kind == "ground_stop"
