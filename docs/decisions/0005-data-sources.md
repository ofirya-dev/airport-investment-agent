# 0005. Data sources

Date: 2026-12-06. Status: accepted. Sources checked live on 2026-12-06.

## Context

The brief asks for public APIs and for growth in flight and passenger capacity. The four example
questions also need congestion, flight distances and a view of constrained supply. No single
public source covers all of this, so the choice is a small set that is free, needs no key,
and can be refreshed by a script.

## Options

| Source | Cost | Access | Freshness | Coverage | Used? |
|---|---|---|---|---|---|
| **BTS T-100 Segment, by origin airport** (`r495-tyji`) | Free | REST API (Socrata), no key | Monthly, ~3-month lag (to 2026-08) | All US and foreign carriers at US airports, cargo included: passengers, seats, departures, distance | Core: demand and capacity |
| **BTS On-Time Performance** | Free | Monthly ZIP files | Monthly (to 2026-09) | Every domestic flight of reporting carriers: delays, taxi-out, distance | Core: congestion, stage length |
| **DOT Consumer Airfare Report, Table 1a** (`tfrh-tu9e`) | Free | REST API (Socrata), no key | Quarterly (to 2026-Q1) | Domestic airport-pair fares and passengers | Pricing power |
| **FAA NAS Status** | Free | REST API (XML), no key | Live | Ground stops, delay programs, closures | Shown, not scored |
| **FAA Passenger Boarding Data** | Free | XLSX file | Annual (CY2025) | Official enplanements and hub class | Size class shown with each airport (not used in scores) |
| **OurAirports** | Free, public domain | CSV files | Continuous | Codes, names, states, open runways | Names, regions, runway counts |
| FAA NASR (5010 data) | Free | Large file bundle behind a script-rendered page | 28-day cycle | Runways, based aircraft, operations | No: OurAirports covers runways, On-Time covers operations |
| OpenSky Network | Free for research | API; history needs an account | Live and historical | ADS-B positions, incomplete coverage | No: positions add little to these questions |
| US Census API | Free | REST API, key required | Annual (ACS) | Population, income by area | No, for now: a demand driver to add next |
| FAA ATADS | Free | Web query reports | Daily | Tower operations counts, including general aviation | No: fresher, but report pages, not an API |
| TSA throughput | Free | Web page and PDFs | Daily | Checkpoint passenger counts | No: fresher, but PDFs, hard to ingest reliably |
| OAG / Cirium schedules | Paid licence | API | Forward-looking | Future schedules and seats, worldwide | No: best data for forward capacity, not free |

Build time for the six used sources, including retries, caching and tests: about one day.

## Decision

T-100 and On-Time as the core; DOT airfare, FAA boardings and OurAirports for context; FAA NAS
Status as the only live call. Each source is labelled as API or file in the snapshot manifest.

## Consequences

- Fully reproducible from public sources with `make refresh`, no keys.
- Backward-looking: the newest month is about three months old, and there are no future schedules.
- Known gaps, stated in answers: On-Time is domestic and reporting carriers only; T-100 includes
  cargo; there is no public gate or terminal capacity data.

## What would change it

A client licence for OAG or Cirium (forward schedules), route-level T-100 for origin-destination
analysis, or Census data to model demand drivers (population and income growth).
