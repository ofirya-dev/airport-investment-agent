from datetime import date
from pathlib import Path

import duckdb
import httpx
import openpyxl
import respx

from airport_agent.data.http import Fetcher
from airport_agent.data.sources import airfare, faa_boardings, ourairports

TODAY = date(2026, 12, 6)


@respx.mock
def test_airfare_keeps_only_the_latest_four_quarters(tmp_path: Path) -> None:
    rows = [
        '"year","quarter","airport_1","airport_2","nsmiles","passengers","fare"',
        *[
            f'"{y}","{q}","BOS","SFO","2704","1500.5","412.3"'
            for y, q in [(2025, 1), (2025, 2), (2025, 3), (2025, 4), (2026, 1)]
        ],
    ]
    respx.get(airfare.RESOURCE_URL).mock(return_value=httpx.Response(200, text="\n".join(rows)))
    respx.get("https://data.transportation.gov/api/views/tfrh-tu9e.json").mock(
        return_value=httpx.Response(200, json={"name": airfare.NAME, "rowsUpdatedAt": 1788457787})
    )
    con = duckdb.connect()

    info = airfare.load(con, Fetcher(tmp_path), today=TODAY)

    assert info.coverage == "2025-Q2 to 2026-Q1 (quarterly, domestic)"
    assert (info.title, info.publisher, info.updated) == (
        airfare.NAME,
        airfare.PUBLISHER,  # the portal gave none, so the known publisher stands
        "2026-09-03",
    )
    assert con.execute("SELECT count(*), min(distance_mi) FROM airfare_market").fetchone() == (
        4,
        2704.0,
    )


def boardings_workbook(path: Path) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(
        [
            "Rank",
            "RO",
            "ST",
            "Locid",
            "City",
            "Airport Name",
            "S/L",
            "Hub",
            "CY 25 Enplanements",
            "CY 24 Enplanements",
            "% Change",
        ]
    )
    sheet.append(
        [
            1,
            "NE",
            "MA",
            "BOS",
            "Boston",
            "General Edward Lawrence Logan Intl",
            "P",
            "L",
            21_000_000,
            20_500_000,
            0.024,
        ]
    )
    sheet.append(
        [
            2,
            "NE",
            "ME",
            "PWM",
            "Portland",
            "Portland International Jetport",
            "P",
            "S",
            1_150_000,
            None,
            None,
        ]
    )
    sheet.append([None, None, None, None, None, "Total", None, None, 22_150_000, None, None])
    workbook.save(path)
    return path.read_bytes()


@respx.mock
def test_faa_boardings_reads_latest_year_and_maps_hub_class(tmp_path: Path) -> None:
    respx.get(faa_boardings.URL_TEMPLATE.format(year=2025)).mock(
        return_value=httpx.Response(200, content=boardings_workbook(tmp_path / "b.xlsx"))
    )
    respx.head(faa_boardings.URL_TEMPLATE.format(year=2025)).mock(
        return_value=httpx.Response(200, headers={"Last-Modified": "Mon, 28 Sep 2026 19:19:55 GMT"})
    )
    con = duckdb.connect()

    info = faa_boardings.load(con, Fetcher(tmp_path / "cache"), today=TODAY)

    assert info.coverage == "CY2025 (annual, commercial service airports)"
    assert info.updated == "2026-09-28"
    assert con.execute("SELECT * FROM faa_boardings ORDER BY airport").fetchall() == [
        ("BOS", "MA", "General Edward Lawrence Logan Intl", "large", 21_000_000, 20_500_000),
        ("PWM", "ME", "Portland International Jetport", "small", 1_150_000, None),
    ]


@respx.mock
def test_faa_boardings_falls_back_to_the_previous_year(tmp_path: Path) -> None:
    respx.get(faa_boardings.URL_TEMPLATE.format(year=2025)).mock(return_value=httpx.Response(404))
    con = duckdb.connect()
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["Locid", "ST", "Airport Name", "Hub", "CY 24 Enplanements", "CY 23 Enplanements"])
    sheet.append(["BOS", "MA", "Logan", "L", 20_500_000, 20_000_000])
    book.save(tmp_path / "b24.xlsx")
    respx.get(faa_boardings.URL_TEMPLATE.format(year=2024)).mock(
        return_value=httpx.Response(200, content=(tmp_path / "b24.xlsx").read_bytes())
    )
    respx.head(faa_boardings.URL_TEMPLATE.format(year=2024)).mock(
        return_value=httpx.Response(200)  # no Last-Modified: the update day stays unknown
    )

    info = faa_boardings.load(con, Fetcher(tmp_path / "cache"), today=TODAY)

    assert info.coverage == "CY2024 (annual, commercial service airports)"
    assert info.updated is None
    assert con.execute("SELECT enplanements FROM faa_boardings").fetchone() == (20_500_000,)


@respx.mock
def test_ourairports_keeps_us_airports_and_open_runways(tmp_path: Path) -> None:
    airports_csv = "\n".join(
        [
            "id,ident,type,name,latitude_deg,longitude_deg,iso_country,iso_region,municipality,"
            "scheduled_service,iata_code",
            "1,KSNA,medium_airport,John Wayne Airport,33.67,-117.86,US,US-CA,Santa Ana,yes,SNA",
            "2,KLAX,large_airport,Los Angeles Intl,33.94,-118.40,US,US-CA,Los Angeles,yes,LAX",
            "3,EGLL,large_airport,Heathrow,51.47,-0.45,GB,GB-ENG,London,yes,LHR",
            "4,K00X,small_airport,No Code Field,40.0,-75.0,US,US-PA,Nowhere,no,",
        ]
    )
    runways_csv = "\n".join(
        [
            "id,airport_ident,length_ft,surface,closed,le_ident,he_ident",
            "10,KSNA,5701,ASP,0,02L,20R",
            "11,KSNA,2887,ASP,0,02R,20L",
            "12,KLAX,12923,CON,0,06L,24R",
            "13,KLAX,3000,TURF,1,08,26",
        ]
    )
    respx.get(ourairports.AIRPORTS_URL).mock(return_value=httpx.Response(200, text=airports_csv))
    respx.get(ourairports.RUNWAYS_URL).mock(return_value=httpx.Response(200, text=runways_csv))
    respx.head(url__startswith="https://davidmegginson.github.io/").mock(
        return_value=httpx.Response(200, headers={"Last-Modified": "Sun, 06 Dec 2026 02:53:56 GMT"})
    )
    con = duckdb.connect()

    infos = ourairports.load(con, Fetcher(tmp_path))

    assert [i.table for i in infos] == ["airports", "runways"]
    assert {i.updated for i in infos} == {"2026-12-06"}
    assert con.execute("SELECT airport, state FROM airports").fetchall() == [
        ("LAX", "CA"),
        ("SNA", "CA"),
    ]
    assert con.execute(
        "SELECT airport, count(*), max(length_ft) FROM runways WHERE hard_surface "
        "GROUP BY airport ORDER BY airport"
    ).fetchall() == [("LAX", 1, 12923), ("SNA", 2, 5701)]
