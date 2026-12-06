# 0004. Data store: DuckDB over a Parquet snapshot

Date: 2026-12-06. Status: accepted.

## Context

The data is small after aggregation (six tables, 3.3 MB of Parquet), read-only at query time and
refreshed in batch. The analytics need windowed sums, joins across sources, a regression for the
fare curve and percentiles. Tests and evals must run offline on the same data.

## Options

| Option | Build time here | Pros | Cons |
|---|---|---|---|
| **DuckDB + Parquet snapshot** | ~2 h | In-process, no server; SQL for windows and joins; reads Parquet directly; files are committed and versioned | Not for concurrent writes (none here) |
| pandas or Polars only | ~2 h | Familiar; no SQL | Window and join logic is harder to review than SQL; still needs a file format |
| SQLite | ~3 h | Ubiquitous, single file | Weak analytics functions (no `regr_slope`, limited windows); binary file diffs badly |
| Postgres | ~4 h | Production-grade, multi-user | A server to run for a read-only 3 MB dataset; offline tests need a container |

## Decision

DuckDB queries over a dated Parquet snapshot in `data/snapshot/`, with a `manifest.json` that
records source URL, API or file, coverage, row count and SHA-256 per table.

## Consequences

- Reproducible: the same snapshot gives the same numbers in the CLI, the agent and the evals.
- `make refresh` rebuilds the snapshot; the diff of `manifest.json` shows what changed.
- The KPI SQL is in one place (`analytics/kpis.py`) and is readable by an analyst.

## What would change it

Many users writing data, or route-level data at a much larger size. Then the snapshot becomes a
warehouse table (for example Postgres, or Parquet on S3 queried by Athena or DuckDB) written by
a scheduled job.
