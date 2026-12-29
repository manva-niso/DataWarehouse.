# Job Market Pulse

[![CI](https://github.com/manva-niso/DataWarehouse./actions/workflows/ci.yml/badge.svg)](https://github.com/manva-niso/DataWarehouse./actions/workflows/ci.yml)
[![Pages](https://github.com/manva-niso/DataWarehouse./actions/workflows/deploy_pages.yml/badge.svg)](https://github.com/manva-niso/DataWarehouse./actions/workflows/deploy_pages.yml)

**Job Market Pulse** is a multi-source job-market data warehouse, automated ELT pipeline, and career intelligence platform built with **Python 3.12**, **DuckDB**, **Databricks SQL**, **BigQuery**, **Streamlit**, **Pandas**, **OpenPyXL**, and **GitHub Pages**.

- **Interactive Live App (Streamlit Cloud):** [https://datawarehouse-de.streamlit.app/](https://datawarehouse-de.streamlit.app/)
- **Instant Public Dashboard (GitHub Pages, auto-refreshed every 12h):** [https://manva-niso.github.io/DataWarehouse./](https://manva-niso.github.io/DataWarehouse./)

## Architecture Highlights

- **Medallion ELT Pipeline**: Ingests live job postings from **Greenhouse, Lever, Ashby, Rippling, and Adzuna** into append-only bronze `raw_*` tables, normalizes and deduplicates in silver staging tables, and loads a star-schema warehouse (`dim_*` + `fact_*`).
- **SCD Type 2 Company Tracking**: Tracks historical company changes via `warehouse/scd2_company.sql` alongside an experience-level parser and automated data-quality checks (`staging/data_quality_checks.py`).
- **11 Analytical Marts**: Hiring velocity, company activity, role market, salary summary, skill demand trends, posting longevity/seasonality, source quality, job match scoring, and application funnel/tracker.
- **Zero-Cloud-Setup Default**: Runs standalone on an embedded **DuckDB** warehouse pulling from 40+ public ATS boards in `config/companies.yaml` with zero API keys required.

## Data & Flow Diagrams

### Medallion Pipeline Flow

```mermaid
flowchart LR
  Src["Greenhouse / Lever /\nAshby / Rippling / Adzuna"] --> Bronze["Bronze: raw_* tables\n(append-only JSON)"]
  Bronze --> Norm["Silver: staging_postings_normalized\n+ data_quality_checks.py"]
  Norm --> Dedup["Silver: staging_postings\n(cross-source dedup)"]
  Dedup --> Gold["Gold: dim_* + fact_*\n+ SCD2 companies"]
  Gold --> Marts["11 Analytical SQL Marts"]
  Marts --> App["Streamlit Multi-Page App"]
  Marts --> Static["export_static_site.py\n-> GitHub Pages (every 12h)"]
```

### Warehouse Star Schema

```mermaid
erDiagram
  DIM_COMPANY ||--o{ FACT_POSTING : posts
  DIM_ROLE ||--o{ FACT_POSTING : classifies
  DIM_DATE ||--o{ FACT_POSTING : published_on
  FACT_POSTING ||--o{ APPLICATION_TRACKER : tracked_by
  DIM_COMPANY {
    int company_sk
    string company_name
    date valid_from
    date valid_to
    bool is_current
  }
  FACT_POSTING {
    string posting_id
    int company_sk
    string source
    string location
    float salary_min
    float salary_max
  }
```

## Dashboard Previews

![Hiring Velocity](docs/screenshots/hiring-velocity.png)
![Skill Demand Trend](docs/screenshots/skill-demand-trend.png)
![Company Activity](docs/screenshots/company-activity.png)
![Application Tracker](docs/screenshots/application-tracker.png)

## Project Structure

```text
.
├── .github/workflows/        # ci.yml & deploy_pages.yml (scheduled 12h Pages refresh)
├── app/                      # Streamlit UI, CRUD helpers, CLI entrypoint (app/cli.py)
│   └── pages/                # Browse, My Matches, My Tracker, Profile, Business Analytics
├── config/                   # companies.yaml, enterprise_portals.yaml, profile.yaml
├── dashboard/                # Dashboard spec & screenshot generator
├── dbio/                     # DuckDB and Databricks SQL I/O adapters
├── docs/                     # Architecture, modules, screenshots
├── export/                   # Static site generator & Excel tracker exporter
├── ingestion/                # ATS & Adzuna extractors + BigQuery I/O
├── marts/                    # 11 analytical SQL marts + refresh runner
├── orchestration/            # Schema loader, pipeline runner, archive encoder, cleanup SQL
├── site/index.html           # Exported static dashboard for GitHub Pages
├── staging/                  # Normalization/deduplication SQL + data quality checks
├── tests/                    # Pytest test suite
├── warehouse/                # Star schema DDL, dimension/fact loaders, SCD2 SQL
├── docker-compose.yml
├── Dockerfile
├── LICENSE
└── pyproject.toml
```

## Quick Start

- **Windows:** `.\start.bat` or `.\start.ps1`
- **macOS / Linux:** `./start.sh`
- **CLI (`uv`):** `uv tool install . && job-market-pulse`
- **Docker:** `docker compose up -d --build` (opens `http://localhost:8501`)

## Environment Variables (Optional)

Default local **DuckDB** mode needs zero API keys. Configure `.env` only for optional cloud/Adzuna integrations:

| Variable | Purpose |
| --- | --- |
| `DB_BACKEND` | Warehouse backend (`duckdb` default, or `databricks`) |
| `DATABRICKS_HOST`, `DATABRICKS_HTTP_PATH`, `DATABRICKS_TOKEN`, `DATABRICKS_CATALOG`, `DATABRICKS_SCHEMA` | Databricks SQL warehouse connection |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `ADZUNA_QUERY`, `ADZUNA_COUNTRY`, `ADZUNA_PAGES` | Optional Adzuna job search extractor |
| `GREENHOUSE_BOARD_TOKEN`, `LEVER_COMPANY_SLUG`, `RIPPLING_BOARD_SLUG` | Optional single-board overrides |

## CLI & Pipeline Entrypoints

- `job-market-pulse` / `jmp` (`app.cli:main`) — Launches the Streamlit app (pass `--ingest` to fetch live postings).
- `python -m orchestration.run_pipeline` — Runs the full bronze → silver → gold → marts ELT pipeline.
- `python -m export.export_static_site` — Generates `site/index.html` for GitHub Pages.
- `python -m export.export_tracker` — Exports `exports/application_tracker.xlsx`.

## Testing

```bash
pytest -v
```

## Known Limitations

- Free-tier Streamlit Cloud may cold-start after idle periods (use the GitHub Pages dashboard for instant load).
- Adzuna ingestion is optional and skipped unless API keys are provided.

## License

MIT License. See [LICENSE](LICENSE).
