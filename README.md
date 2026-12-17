# Job Market Pulse

Job Market Pulse is a multi-source job-market data warehouse, automated ELT pipeline, and career intelligence platform.
It ingests live job postings from **Greenhouse, Lever, Ashby, Rippling, and Adzuna**, normalizes and deduplicates records, loads a star schema with SCD Type 2 company tracking, publishes 11 analytical marts, and serves both an interactive **Streamlit** application and an instant-load **GitHub Pages** dashboard.

---

## 🌐 Live Dashboards & One-Click Try

| Access Mode | Link / Command | Notes |
|---|---|---|
| **💼 Interactive Live App (Streamlit Cloud)** | **[https://datawarehouse-de.streamlit.app/](https://datawarehouse-de.streamlit.app/)** | Full multi-page interactive app (Browse, My Matches, Bookmarks & Notes, Business Analytics, Excel Export) |
| **⚡ Instant Public Dashboard (GitHub Pages)** | **[https://manva-niso.github.io/DataWarehouse./](https://manva-niso.github.io/DataWarehouse./)** | Always-on static dashboard (0s cold start), auto-updated every 12h via GitHub Actions from live warehouse ingestion |
| **🖥️ One-Click Run (Windows)** | `.\start.bat` or `.\start.ps1` | Auto-installs deps, initializes local DuckDB warehouse, opens `http://127.0.0.1:8501` |
| **🐧 One-Click Run (macOS / Linux)** | `./start.sh` | Auto-installs deps, initializes local DuckDB warehouse, opens `http://127.0.0.1:8501` |
| **📦 Global CLI Install (`uv`)** | `uv tool install .` then `job-market-pulse` | Run from anywhere; auto-creates `~/.job-market-pulse/data/job_market_pulse.duckdb` |
| **🐳 Zero-`.env` Docker** | `docker compose up -d --build` | Runs immediately in local DuckDB mode at `http://localhost:8501` |

> **Zero Cloud Setup Required:** By default, Job Market Pulse runs standalone on an embedded **DuckDB** warehouse and pulls from 40+ public ATS boards in `config/companies.yaml` with **zero API keys**. No dummy data is shipped—on first launch, click **🔄 Ingest Real Live Jobs Now** (or pass `--ingest`) to populate real postings.

---

## 🚀 Pipeline Flow & Architecture Guides

- 🏗️ [**Pipeline Architecture & Sequence Flow**](docs/architecture.md) — Complete Medallion architecture, data flow diagram, and end-to-end execution sequence diagram.
- 📦 [**Module Dependency Flow Graph**](docs/modules.md) — Dependency flow and module contracts across the pipeline.
- 📚 [**Master Documentation Directory**](../docs/README.md) — Enterprise scaling plan, engineering roadmap, interview JD alignment, and deployment guides.

## What It Does

```text
Adzuna (optional) / Greenhouse / Lever / Ashby / Rippling
        |
        v
raw_* tables                append-only JSON bronze layer
        |
        v
staging_postings_normalized source-specific parsing and cleansing
        |
        v
staging_postings            cross-source deduplication
        |
        v
dim_* + fact_*              star-schema warehouse, experience parser & SCD2 companies
        |
        v
mart_* views (11 marts)     dashboard, matching engine & export contract
        |
        +--> Interactive Streamlit Web App (app/Home.py)
        +--> Static GitHub Pages Dashboard (site/index.html + site/data/dashboard.json)
        +--> Formatted Excel Tracker (exports/*.xlsx)
        +--> Compressed Cold-Storage Archive (exports/*.jsonl.gz)
```

---

## ⚡ CLI & Quick Start Commands

Install & run locally with `uv`:

```bash
uv sync
uv run job-market-pulse
```

Useful CLI flags:

```bash
# Initialize schema & marts only (DuckDB)
uv run job-market-pulse --init-only

# Ingest real live postings, run full ELT pipeline, then launch the web app
uv run job-market-pulse --ingest

# Headless ingest + build static GitHub Pages JSON snapshot
uv run job-market-pulse --ingest --build-site --no-ui

# Export saved opportunities to Excel
uv run job-market-pulse --export exports/application_tracker.xlsx --no-ui

# Force Databricks backend instead of local DuckDB
uv run job-market-pulse --backend databricks
```

Run the full automated test suite:

```bash
uv run pytest
```

---

## 🗄️ Dual Warehouse Backends (DuckDB Default + Optional Databricks)

`dbio/` automatically selects the warehouse backend:

1. **Local Standalone (`duckdb` — Default):** Used automatically whenever `DB_BACKEND=duckdb` or Databricks credentials are unset/placeholders. Stores data in `data/job_market_pulse.duckdb` (or `~/.job-market-pulse/data/job_market_pulse.duckdb` when installed globally via `uv tool install`).
2. **Cloud Lakehouse (`databricks` — Optional):** Activated automatically when `DATABRICKS_HOST`, `DATABRICKS_HTTP_PATH`, and `DATABRICKS_TOKEN` are configured in `.env` (or Streamlit Cloud Secrets), or via `DB_BACKEND=databricks`.

Use `.env.example` as an optional template if you want to connect Databricks or add Adzuna credentials:

```text
DB_BACKEND=duckdb
DATABRICKS_HOST=dbc-your-id.cloud.databricks.com
DATABRICKS_HTTP_PATH=/sql/1.0/warehouses/your-warehouse-id
DATABRICKS_TOKEN=dapi_your_access_token
DATABRICKS_CATALOG=workspace
DATABRICKS_SCHEMA=default

ADZUNA_APP_ID=your_adzuna_app_id
ADZUNA_APP_KEY=your_adzuna_app_key
ADZUNA_QUERY=data engineer
ADZUNA_COUNTRY=in
ADZUNA_PAGES=1
```

> **Note:** Leaving `ADZUNA_*` blank or at placeholder values cleanly skips Adzuna while still ingesting all public Greenhouse, Lever, Ashby, and Rippling company boards configured in `config/companies.yaml`. You can also enter session-only Adzuna credentials directly inside the app's **Profile → Optional External Integrations** panel.

---

## 🌐 Deploying Your Own GitHub Pages Dashboard

The included workflow [`.github/workflows/deploy_pages.yml`](.github/workflows/deploy_pages.yml) builds and publishes `site/` automatically every 12 hours and on every push to `main`:

1. In your GitHub repository, open **Settings → Pages** and set **Source** to **GitHub Actions**.
2. *(Optional)* In **Settings → Secrets and variables → Actions**, add `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` if you want Adzuna listings included alongside the 40+ public ATS boards.
3. Run the **Deploy GitHub Pages Dashboard** workflow (or push to `main`). Your instant-load dashboard is live at `https://<username>.github.io/<repo>/`.

---

## Repository Guide

| Path | Purpose |
|---|---|
| `app/` | Unified CLI (`cli.py`), Streamlit entrypoint (`Home.py`), pages (`Browse`, `My Matches`, `My Tracker`, `Profile`, `Business Analytics`), and CRUD layer |
| `dbio/` | Dual-backend SQL router (`duckdb_io.py` & `databricks.py`) + auto-initialization |
| `ingestion/` | REST API clients (`adzuna`, `greenhouse`, `lever`, `rippling`, `ashby`) and raw payload writers |
| `staging/` | Five-source normalization, cross-source deduplication, and data-quality checks |
| `warehouse/` | Schema DDL, dimensional/fact loaders, experience-level parser, and SCD2 company logic |
| `marts/` | 11 analytical mart SQL views (`mart_*`) and view refresh runner |
| `orchestration/` | Schema bootstrap, locked pipeline runner, retention cleanup, and cold-storage encoder |
| `export/` | Excel tracker exporter and static GitHub Pages JSON snapshot exporter |
| `site/` | Instant-load static GitHub Pages dashboard (`index.html`) |
| `.github/workflows/` | Automated CI (`ci.yml`) and 12h GitHub Pages pipeline/deploy (`deploy_pages.yml`) |
| `config/` | Curated public company boards (`companies.yaml`), `enterprise_portals.yaml`, and `profile.yaml` |
| `tests/` | Automated unit and end-to-end DuckDB integration tests |

---

## Data Rules

- Raw tables append one JSON text payload per source row.
- Staging normalizes source-specific fields into one common shape and classifies `role_family` (`DE`, `DA`, `DS`, `BI`, `SWE`, `OTHER`).
- Cross-source deduplication uses normalized company, title, and location; earliest `first_seen_at` is retained while `last_seen_at` advances on re-seen records.
- Facts are upserted on `(posting_id, date_posted)` and stale postings are encoded into compressed `.jsonl.gz` cold storage after the retention window.
- `is_likely_closed` is computed downstream in marts when `closing_date` passes or `last_seen_at` ages past the active threshold.
- SCD2 company versions are created only when tracked display attributes change.
- Each source is isolated; missing optional credentials (`Adzuna`) skip cleanly without blocking public ATS ingestion.

---

## GitHub

Repository:

```text
https://github.com/manva-niso/DataWarehouse.
```
