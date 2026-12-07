"""OurAirports: names, locations, US state and runways for every US airport with an IATA code.

Source: https://ourairports.com/data/ (public domain, community-maintained)
Used to resolve loose names ("LA", "Santa Ana", "New England") and to count usable runways.
"""

from __future__ import annotations

import duckdb

from airport_agent.data.http import Fetcher
from airport_agent.data.sources import SourceInfo

AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
RUNWAYS_URL = "https://davidmegginson.github.io/ourairports-data/runways.csv"
PAGE_URL = "https://ourairports.com/data/"
HARD_SURFACES = ("ASP", "CON", "PEM", "BIT", "ASPH", "CONC", "ASPHALT", "CONCRETE")


def load(con: duckdb.DuckDBPyConnection, fetcher: Fetcher) -> list[SourceInfo]:
    airports = fetcher.download(AIRPORTS_URL, suffix=".csv").as_posix()
    runways = fetcher.download(RUNWAYS_URL, suffix=".csv").as_posix()
    con.execute(
        """
        CREATE OR REPLACE TABLE airports AS
        SELECT
            iata_code AS airport,
            ident AS icao,
            name,
            municipality AS city,
            substr(iso_region, 4) AS state,
            type,
            scheduled_service = 'yes' AS scheduled_service,
            CAST(latitude_deg AS DOUBLE) AS latitude,
            CAST(longitude_deg AS DOUBLE) AS longitude
        FROM read_csv(?, header = true, all_varchar = true)
        WHERE iso_country = 'US' AND coalesce(iata_code, '') <> '' AND type <> 'closed'
        ORDER BY airport
        """,
        [airports],
    )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE runways AS
        SELECT
            a.airport,
            r.le_ident || '/' || r.he_ident AS runway,
            TRY_CAST(r.length_ft AS INTEGER) AS length_ft,
            upper(r.surface) AS surface,
            upper(r.surface) IN {HARD_SURFACES} AS hard_surface
        FROM read_csv(?, header = true, all_varchar = true) AS r
        JOIN airports AS a ON a.icao = r.airport_ident
        WHERE coalesce(r.closed, '0') = '0'
        ORDER BY a.airport, runway
        """,
        [runways],
    )
    publisher = "OurAirports (community-maintained, public domain)"
    return [
        SourceInfo(
            "airports",
            "OurAirports open data: airports.csv",
            PAGE_URL,
            "file",
            "current (US airports with an IATA code)",
            publisher,
            fetcher.last_modified(AIRPORTS_URL),
        ),
        SourceInfo(
            "runways",
            "OurAirports open data: runways.csv",
            PAGE_URL,
            "file",
            "current (open runways only)",
            publisher,
            fetcher.last_modified(RUNWAYS_URL),
        ),
    ]
