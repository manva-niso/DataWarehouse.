# Job Market Pulse

**Job Market Pulse** is a multi-source job-market data warehouse, automated ELT pipeline, and career intelligence platform built with **Python 3.12**, **DuckDB**, **Databricks SQL**, **BigQuery**, **Streamlit**, **Pandas**, **OpenPyXL**, and **GitHub Pages**.

- **Interactive Live App (Streamlit Cloud):** [https://datawarehouse-de.streamlit.app/](https://datawarehouse-de.streamlit.app/)
- **Instant Public Dashboard (GitHub Pages):** [https://manva-niso.github.io/DataWarehouse./](https://manva-niso.github.io/DataWarehouse./)

## Architecture Highlights

- **Medallion ELT Pipeline**: Ingests live job postings from **Greenhouse, Lever, Ashby, Rippling, and Adzuna** into append-only bronze `raw_*` tables, normalizes and deduplicates in silver staging tables, and loads a star-schema warehouse (`dim_*` + `fact_*`).
- **SCD Type 2 Company Tracking**: Tracks historical company changes via `warehouse/scd2_company.sql` alongside an experience-level parser and automated data-quality checks (`staging/data_quality_checks.py`).
- **11 Analytical Marts**: Pre-built SQL marts covering hiring velocity, company activity, role market, salary summary, skill demand trends, posting longevity/seasonality, source quality, job match scoring, and application funnel/tracker.
- **Zero-Cloud-Setup Default**: Runs standalone on an embedded **DuckDB** warehouse pulling from 40+ public ATS boards in `config/companies.yaml` with zero API keys required.
- **Dual Serving Layer**: Multi-page **Streamlit** app (Browse, My Matches, My Tracker, Profile, Business Analytics, Excel export) plus an auto-refreshed static **GitHub Pages** site exported by `export/export_static_site.py`.

## Project Structure

```text
.
├── .github/workflows/        # ci.yml & deploy_pages.yml (scheduled Pages refresh)
├── app/                      # Streamlit UI, CRUD helpers, CLI entrypoint (app/cli.py)
│   └── pages/                # Browse, My Matches, My Tracker, Profile, Business Analytics
├── config/                   # companies.yaml, enterprise_portals.yaml, profile.yaml
├── dashboard/                # Dashboard spec and screenshot generator
├── dbio/                     # DuckDB and Databricks SQL I/O adapters
├── docs/                     # Architecture, modules, and screenshots
├── export/                   # Static site generator & Excel tracker exporter
├── ingestion/                # Greenhouse, Lever, Ashby, Rippling, Adzuna & BigQuery extractors
├── marts/                    # 11 analytical SQL marts + refresh runner
├── orchestration/            # Schema loader, pipeline runner, archive encoder, cleanup SQL
├── site/index.html           # Exported static dashboard for GitHub Pages
├── staging/                  # Normalization/deduplication SQL + data quality checks
├── tests/                    # Pytest test suite
├── warehouse/                # Star schema DDL, dimension/fact loaders, SCD2 SQL
├── docker-compose.yml
├── Dockerfile
└── pyproject.toml
```

## Quick Start

### One-Click Run

- **Windows:** `.\start.bat` or `.\start.ps1`
- **macOS / Linux:** `./start.sh`

### Manual Install (`uv`)

```bash
uv tool install .
job-market-pulse
```

Or run locally via Docker Compose:

```bash
docker compose up -d --build
```

The Streamlit app opens at `http://localhost:8501`.

## CLI & Pipeline Entrypoints

This platform is driven by CLI commands, scheduled workflows, and Streamlit rather than a REST API:

- `job-market-pulse` / `jmp` (`app.cli:main`) — Launches the Streamlit app (auto-creates local DuckDB warehouse; pass `--ingest` to fetch live postings).
- `python -m orchestration.run_pipeline` — Runs the full bronze → silver → gold → marts ELT pipeline.
- `python -m export.export_static_site` — Generates `site/index.html` for GitHub Pages.
- `python -m export.export_tracker` — Exports the Excel application tracker (`exports/application_tracker.xlsx`).

## Testing

```bash
pytest -v
```
