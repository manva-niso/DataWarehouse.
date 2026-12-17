# Job Market Pulse Project Guide

## Purpose

Job Market Pulse is a multi-source job-posting warehouse for discovering,
filtering, tracking, and analyzing job opportunities. It is also a complete
data engineering portfolio project showing REST ingestion, JSON handling,
Delta Lake modeling, SQL transformations, idempotent loads, data quality,
orchestration, analytics marts, and downstream consumption.

## System Boundary

The system ingests from five public/API job sources (`Adzuna`, `Greenhouse`, `Lever`, `Rippling`, `Ashby`) and delivers 11 reusable analytical mart views, a multi-page Streamlit web application (`app/Home.py`), a standalone CLI (`job-market-pulse`), an automated 12-hour GitHub Pages static dashboard (`site/index.html`), compressed DB + `.jsonl.gz` cold storage, and an Excel tracker.

```text
REST APIs (Adzuna optional + Greenhouse / Lever / Rippling / Ashby)
  -> ingestion extractors
  -> raw_* bronze tables (DuckDB local or Databricks Delta)
  -> staging SQL (normalization + cross-source deduplication)
  -> star-schema warehouse (dim_*, fact_*, job_posting_detail, SCD2, cold_storage_archive)
  -> 11 mart_* views
  -> Streamlit App / Static GitHub Pages Dashboard / Excel / Power BI / Tableau
```

## Technology

- Python 3.12+
- `uv` for dependency, lockfile, and CLI packaging (`pyproject.toml` / `job-market-pulse`)
- **Dual Warehouse Backend**:
  - **DuckDB** (default standalone local single-file analytical warehouse, zero cloud setup)
  - **Databricks Free Edition** (optional Unity Catalog `workspace.default` + Delta Lake via `databricks-sql-connector`)
- **Streamlit** multi-page intelligence app (`https://datawarehouse-de.streamlit.app/`)
- **GitHub Pages + Actions** (`https://manva-niso.github.io/DataWarehouse./`) for always-on static analytics
- Requests, OpenPyXL, PyYAML, Pytest, Matplotlib

## Folder Responsibilities

### `ingestion/`

Each extractor returns a list of Python dictionaries. The functions are
source-isolated so a failure in one source does not prevent the other sources
from running.

`bigquery_io.py` retains the historical public function name
`write_to_bigquery_raw` for contract compatibility, but it writes to
Databricks through `dbio`.

### `dbio/`

This is the only Python database access layer. It provides:

- `run_sql`: execute one SQL statement
- `run_sql_script`: split and execute multi-statement SQL files
- `query_rows`: return query results as dictionaries
- `insert_rows`: size-aware multi-row inserts under Databricks parameter limits

The connector opens a connection per operation. Multi-row inserts are used
because Free Edition has high per-statement latency and parameterized queries
have an approximately 1 MB combined parameter limit.

### `staging/`

`01_normalize_postings.sql` has one UNION ALL branch for each source. It
converts differing JSON fields and date formats into the common posting shape.

`02_deduplicate.sql` groups repeated pulls and applies the cross-source key:

```text
lower(company_name) + title + normalized_location
```

### `warehouse/`

`schema.sql` creates all Delta tables. `load_dimensions.sql` builds the date,
location, skill, and company dimensions. `scd2_company.sql` closes old company
versions and opens a new current version only when the tracked display
attribute changes. `load_facts.sql` upserts job facts and rebuilds skill
mentions.

### `marts/`

Marts are the presentation contract. They contain the business-friendly
columns used by Excel, Power BI, and Tableau. Consumers should not reproduce
warehouse joins themselves unless they have a specific analytical reason.

### `orchestration/`

`apply_schema.py` applies the DDL one statement at a time. `run_pipeline.py`
coordinates source extraction, raw writes, staging, DQ, warehouse loads,
marts, logging, and lock handling. `cleanup_raw_tables.sql` supports positive
retention windows.

## Table Catalogue

### Raw tables

| Table | Contents |
|---|---|
| `raw_adzuna` | Adzuna JSON text, run ID, ingestion timestamp |
| `raw_greenhouse` | Greenhouse JSON text, run ID, ingestion timestamp |
| `raw_lever` | Lever JSON text, run ID, ingestion timestamp |
| `raw_rippling` | Rippling detail JSON text, run ID, ingestion timestamp |
| `raw_ashby` | Ashby JSON text, run ID, ingestion timestamp |

### Dimensions

| Table | Key purpose |
|---|---|
| `dim_company` | SCD Type 2 company identity and display history |
| `dim_location` | Raw and normalized location values |
| `dim_skill` | Seed skill dictionary |
| `dim_date` | Calendar attributes for posted dates |
| `dim_source` | Fixed source vocabulary |

### Facts and tracking

| Table | Contents |
|---|---|
| `fact_job_posting` | Current deduplicated job postings |
| `fact_job_posting_archive` | Lean historical metadata for archived postings (retains longitudinal SQL mart coverage) |
| `job_posting_detail` | Descriptions, URLs, salary ranges, employment types, experience & fresher flags |
| `cold_storage_archive` | Gzip-compressed Base64 payloads for persistent cold storage across local & cloud |
| `fact_posting_skill_mention` | Posting-to-skill many-to-many rows |
| `applications` | User-maintained application dates & status lifecycle |
| `job_notes` | Private user research notes per posting |
| `hidden_jobs` | Dismissed postings excluded from Browse & Matches |
| `user_profile` | Single-row target career profile for match scoring |

### Logs

| Table | Contents |
|---|---|
| `pipeline_run_log` | Per-source and overall run status/counts |
| `data_quality_log` | DQ rule results and affected-row counts |

## Operating Sequence

1. **Quick Start (Standalone DuckDB)**: Run `.\start.bat` (Windows), `./start.sh` (macOS/Linux), or `uv run job-market-pulse` — schema and marts auto-initialize on first launch.
2. *(Optional)* Copy `.env.example` to `.env` if connecting to Databricks or adding Adzuna credentials.
3. Add or update public boards in `config/companies.yaml`.
4. Run ingestion + ELT + retention cleanup:
   `uv run job-market-pulse --ingest` (or `uv run python -m orchestration.run_pipeline`), which automatically runs `archive_stale_postings(retention_days=7)` and `cleanup_raw_tables(retention_days=30)`.
5. Build the static GitHub Pages snapshot anytime with `uv run job-market-pulse --build-site --no-ui`.

## How to Inspect Jobs

The normal job view is:

```sql
SELECT *
FROM workspace.default.mart_application_tracker
ORDER BY date_posted DESC;
```

Use `fact_job_posting` when you need warehouse keys and source IDs. Use
`raw_*` only when investigating source payloads or parsing behavior.

## How to Extend the Project

To add a new company, add its public board identifier to
`config/companies.yaml`, then run the pipeline. To add a new source:

1. Implement and test the extractor in `ingestion/`.
2. Add its raw table to `warehouse/schema.sql`.
3. Add its normalization branch to `staging/01_normalize_postings.sql`.
4. Add its source ID to the source dimension seed.
5. Add configuration and source-level tests.
6. Run the full pipeline and verify DQ, facts, marts, and export behavior.

Do not insert manually into gold facts to add jobs. The raw-to-staging-to-gold
path is the source of truth.

## External Consumers

External projects should read `workspace.default.mart_*` views. They can use:

- Databricks SQL editor
- Databricks SQL Connector for Python
- JDBC or ODBC
- Power BI Databricks connector
- Tableau Databricks connector
- The generated Excel workbook

Examples and output-specific guidance are in `../docs/outputs-guide.md`.

## Verification Status

The current verified state includes 5 integrated sources (Adzuna, Greenhouse, Lever, Rippling, Ashby), dual DuckDB/Databricks execution via `dbio`, 11 analytical mart views, persistent `cold_storage_archive` + lean `fact_job_posting_archive`, automated 30-day raw cleanup, the `job-market-pulse` CLI + 1-click launchers, GitHub Pages static export + CI/CD workflows, and **92 passing tests** (`uv run pytest`).
