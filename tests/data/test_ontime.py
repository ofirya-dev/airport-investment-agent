import zipfile
from datetime import date
from pathlib import Path

import duckdb
import httpx
import pytest
import respx

from airport_agent.data.http import Fetcher
from airport_agent.data.sources import ontime

HEADER = "Year,Month,Origin,Dest,Cancelled,Distance,TaxiOut,DepDelayMinutes,DepDel15,Extra\n"


def month_zip(tmp_path: Path, rows: list[str]) -> bytes:
    archive = tmp_path / "month.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("On_Time_(1987_present)_2026_9.csv", HEADER + "".join(rows))
        bundle.writestr("readme.html", "<html></html>")
    return archive.read_bytes()


def test_month_url_has_no_zero_padding() -> None:
    assert ontime.month_url(date(2026, 9, 1)).endswith("_2026_9.zip")


@respx.mock
def test_latest_months_starts_from_newest_published(tmp_path: Path) -> None:
    respx.head(ontime.month_url(date(2026, 11, 1))).mock(return_value=httpx.Response(404))
    respx.head(ontime.month_url(date(2026, 10, 1))).mock(return_value=httpx.Response(404))
    respx.head(ontime.month_url(date(2026, 9, 1))).mock(return_value=httpx.Response(200))

    months = ontime.latest_months(Fetcher(tmp_path), date(2026, 12, 6), count=3)

    assert months == [date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1)]


@respx.mock
def test_latest_months_fails_when_nothing_is_published(tmp_path: Path) -> None:
    respx.head(url__startswith="https://transtats.bts.gov/").mock(return_value=httpx.Response(404))

    with pytest.raises(RuntimeError, match="no On-Time file"):
        ontime.latest_months(Fetcher(tmp_path), date(2026, 12, 6))


@respx.mock
def test_load_aggregates_flights_per_route_and_month(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ontime, "latest_months", lambda _fetcher, _today: [date(2026, 9, 1)])
    rows = [
        "2026,9,ANC,SEA,0.00,1448.00,12.00,0.00,0.00,\n",
        "2026,9,ANC,SEA,0.00,1448.00,18.00,30.00,1.00,\n",
        "2026,9,ANC,SEA,1.00,1448.00,,,,\n",  # cancelled: no taxi or delay values
        "2026,9,ANC,ORD,0.00,2846.00,20.00,5.00,0.00,\n",
    ]
    respx.get(ontime.month_url(date(2026, 9, 1))).mock(
        return_value=httpx.Response(200, content=month_zip(tmp_path, rows))
    )
    respx.head(ontime.month_url(date(2026, 9, 1))).mock(
        return_value=httpx.Response(200, headers={"Last-Modified": "Thu, 19 Nov 2026 14:28:38 GMT"})
    )
    con = duckdb.connect()

    info = ontime.load(con, Fetcher(tmp_path / "cache"), today=date(2026, 12, 6))

    assert info.coverage.startswith("2026-09 to 2026-09")
    assert info.updated == "2026-11-19"  # the day the newest month's file was published
    sea = con.execute(
        "SELECT flights, cancelled, distance_mi, taxi_out_min_sum / taxi_out_n, "
        "dep_delay_min_sum / dep_delay_n, dep_delayed_15 "
        "FROM ontime_route_month WHERE dest = 'SEA'"
    ).fetchone()
    assert sea == (3, 1, 1448.0, 15.0, 15.0, 1)
    assert con.execute("SELECT count(*) FROM ontime_route_month").fetchone() == (2,)
