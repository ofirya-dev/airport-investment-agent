# Data: sources, freshness, limits, and what is kept

## Sources and freshness

Names are the publishers' own. Each source is used up to its latest published period; the
update date is what the publisher reports, recorded by `make refresh` in
`data/snapshot/manifest.json` and shown in the app's data panel.

| Source (publisher) | Access | Period in snapshot | Updated by the source | Use |
|---|---|---|---|---|
| [AFF - T100 Segment Summary By Origin Airport](https://data.bts.gov/d/r495-tyji) (BTS) | API (Socrata) | 2019-01 to 2026-08, monthly | 2026-11-18 | Passengers, seats, departures, distance |
| [Reporting Carrier On-Time Performance (1987-present)](https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ) (BTS) | Monthly files | 2025-10 to 2026-09 | 2026-11-19 (newest month) | Taxi-out, delays, flight distance |
| [Consumer Airfare Report: Table 1a - All U.S. Airport Pair Markets](https://data.transportation.gov/d/tfrh-tu9e) (DOT) | API (Socrata) | 2025-Q2 to 2026-Q1 | 2026-09-03 | Fare premium |
| [Passenger Boarding (Enplanement) and All-Cargo Data for U.S. Airports](https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger) (FAA) | XLSX file | CY2025 | 2026-09-28 | Hub class |
| [OurAirports open data](https://ourairports.com/data/) (community, public domain) | CSV files | current | 2026-12-06 | Names, states, runways |
| [CATS Form 127: Operating and Financial Summary](https://cats.airports.faa.gov/reports) (FAA) | CSV exports, by FAA region | FY2025 (sponsor fiscal years) | 2026-11-24 | Operating revenue per enplanement, beside the score |
| [T-100 Segment (All Carriers)](https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FMG) (BTS) | Download form, monthly files | 2025-09 to 2026-08 | accessed 2026-12-08 | Long-haul share by route (supplementary: if missing, a labelled estimate) |
| FAA NAS Status | API, live | at question time | live | Current delays, shown not scored |

CATS has no download API: the nine regional CSV exports are committed in `data/raw/cats/`, and a
refresh re-exports them by hand (steps in `src/airport_agent/data/sources/cats.py`). Filings are
self-reported by airport sponsors; a few report a figure far from their peers (LAL, about $492
per enplanement, from 24,185 filed enplanements), which the percentile keeps from distorting
the comparison. No source needs a key. The snapshot was built on 2026-12-07; `make refresh` rebuilds it
(downloads about 400 MB). Sources considered and rejected are in
[decisions §5](decisions.md#5-data-sources).

Limitations:
- BTS data lags by about three months.
- On-Time covers domestic flights of the larger (reporting) carriers only.
- T-100 includes all-cargo carriers, which matters at cargo hubs such as Anchorage.
- No gate or terminal-capacity data is ingested: terminal pressure is inferred from passengers
  and load factor. Runway count is not runway capacity.
- Local limits come only from `data/reference/binding_constraints.csv`: 20 rows of legal or
  regulatory limits (FAA slot and hourly limits, perimeter rules, the SNA settlement agreement, the
  DAL gate cap, curfews at SNA, LGB and SAN), each with the official page it was read from and
  the date checked (2026-12-08). It is not a survey: an airport not listed is "not checked".
  Funded projects and gate counts are not in the data.

## Conversations and data kept

Each conversation is a thread, listed in the sidebar; several can answer at once, and a page
refresh or server restart keeps them. Threads hold the questions, answers and tool results,
in SQLite by default (`THREADS_DB`, default `.cache/threads.sqlite`) or in DynamoDB when
`THREADS_TABLE` is set, for hosts without a persistent disk. Removing a thread hides it; every
thread can be purged 30 days after its last activity (SQLite at startup and every 100 new
threads; DynamoDB by TTL, usually within days). No account or email is collected. Details and
alternatives (including LangGraph's checkpointer): [decisions §11](decisions.md#11-conversation-threads),
[§12](decisions.md#12-conversation-storage-dynamodb).

Services that receive data, and what they get:

| Service | Receives | When |
|---|---|---|
| OpenAI | Questions, conversation history and tool results; recorded audio for transcription | Every answer; voice input |
| ElevenLabs | Answer text to read aloud | Spoken answers, when its key is set |
| AWS (eu-central-1) | Threads in DynamoDB; the hosted app on Lightsail | When `THREADS_TABLE` is set; the demo host |
