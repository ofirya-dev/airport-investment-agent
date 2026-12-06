from pathlib import Path

import duckdb
import httpx
import pytest
import respx

from airport_agent.data import socrata
from airport_agent.data.http import Fetcher
from airport_agent.data.sources import t100

FIXTURES = Path(__file__).parent / "fixtures"


def page(rows: list[str], header: str = '"a","b"') -> httpx.Response:
    return httpx.Response(200, text="\n".join([header, *rows]) + "\n")


@respx.mock
def test_fetch_csv_pages_until_a_short_page(tmp_path: Path) -> None:
    pages = {"0": page(['"1","x"', '"2","y"']), "2": page(['"3","z"'])}
    route = respx.get("https://portal.test/resource/abcd-1234.csv").mock(
        side_effect=lambda request: pages[request.url.params["$offset"]]
    )

    files = socrata.fetch_csv(
        Fetcher(tmp_path),
        "https://portal.test/resource/abcd-1234.csv",
        select="a,b",
        order="a",
        page_size=2,
    )

    assert route.call_count == 2
    assert len(files) == 2


@respx.mock
def test_fetch_csv_sends_app_token_only_when_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(socrata.APP_TOKEN_ENV, "token-123")
    route = respx.get("https://portal.test/resource/abcd-1234.csv").mock(return_value=page([]))

    files = socrata.fetch_csv(
        Fetcher(tmp_path), "https://portal.test/resource/abcd-1234.csv", select="a", order="a"
    )

    assert files == []
    assert route.calls.last.request.headers["X-App-Token"] == "token-123"


@respx.mock
def test_t100_load_normalises_types_and_missing_international(tmp_path: Path) -> None:
    respx.get(t100.RESOURCE_URL).mock(
        return_value=httpx.Response(200, content=(FIXTURES / "t100_page.csv").read_bytes())
    )
    con = duckdb.connect()

    info = t100.load(con, Fetcher(tmp_path))

    assert info.table == "t100_airport_month"
    assert info.coverage == "2026-08 to 2026-08 (monthly)"
    anc = con.execute(
        "SELECT departures, intl_departures, intl_avg_distance_mi, month "
        "FROM t100_airport_month WHERE airport = 'ANC'"
    ).fetchone()
    assert anc is not None
    assert anc[0] == 9005
    assert anc[1] == 1050
    assert anc[2] == pytest.approx(4349.6, abs=0.1)
    assert str(anc[3]) == "2026-08-01"
    pvd_intl = con.execute(
        "SELECT intl_departures, intl_passengers FROM t100_airport_month WHERE airport = 'PVD'"
    ).fetchone()
    assert pvd_intl == (0, 0)
