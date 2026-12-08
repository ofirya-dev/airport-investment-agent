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


T100_VIEW = "https://data.bts.gov/api/views/r495-tyji.json"


@respx.mock
def test_dataset_info_reads_name_publisher_and_update_day(tmp_path: Path) -> None:
    respx.get("https://portal.test/api/views/abcd-1234.json").mock(
        return_value=httpx.Response(
            200,
            json={"name": " AFF - Example ", "attribution": "BTS", "rowsUpdatedAt": 1795014446},
        )
    )

    info = socrata.dataset_info(Fetcher(tmp_path), "https://portal.test/resource/abcd-1234.csv")

    assert info == socrata.DatasetInfo(name="AFF - Example", publisher="BTS", updated="2026-11-18")


@respx.mock
def test_dataset_info_is_none_when_the_portal_fails(tmp_path: Path) -> None:
    respx.get("https://portal.test/api/views/abcd-1234.json").mock(return_value=httpx.Response(404))

    fetcher = Fetcher(tmp_path)

    assert socrata.dataset_info(fetcher, "https://portal.test/resource/abcd-1234.csv") is None


@respx.mock
def test_t100_load_normalises_types_and_missing_international(tmp_path: Path) -> None:
    respx.get(t100.RESOURCE_URL).mock(
        return_value=httpx.Response(200, content=(FIXTURES / "t100_page.csv").read_bytes())
    )
    respx.get(T100_VIEW).mock(
        return_value=httpx.Response(
            200,
            json={
                "name": "AFF - T100 Segment Summary By Origin Airport",
                "attribution": "U.S. DOT/Bureau of Transportation Statistics",
                "rowsUpdatedAt": 1795014446,
            },
        )
    )
    con = duckdb.connect()

    info = t100.load(con, Fetcher(tmp_path))

    assert info.table == "t100_airport_month"
    assert info.coverage == "2026-08 to 2026-08 (monthly)"
    assert (info.title, info.updated) == (
        "AFF - T100 Segment Summary By Origin Airport",
        "2026-11-18",
    )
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
    # An empty average distance stays unknown rather than becoming 0 miles.
    pvd_distance = con.execute(
        "SELECT intl_avg_distance_mi FROM t100_airport_month WHERE airport = 'PVD'"
    ).fetchone()
    assert pvd_distance == (None,)


@respx.mock
def test_t100_falls_back_to_the_known_name_without_metadata(tmp_path: Path) -> None:
    respx.get(t100.RESOURCE_URL).mock(
        return_value=httpx.Response(200, content=(FIXTURES / "t100_page.csv").read_bytes())
    )
    respx.get(T100_VIEW).mock(return_value=httpx.Response(503))

    info = t100.load(duckdb.connect(), Fetcher(tmp_path, attempts=1))

    assert (info.title, info.publisher, info.updated) == (t100.NAME, t100.PUBLISHER, None)
