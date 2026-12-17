# Module Graph

| Module | Status | Depends on | Exposes |
|---|---|---|---|
| `dbio` | live | `duckdb` / `databricks-sql-connector`, `.env` / `st.secrets` | Dual-backend router (`duckdb_io.py` + `databricks.py`), `ensure_initialized()` |
| `ingestion` | live | `config/`, `.env` (optional for Adzuna) | 5 source extractors (`adzuna`, `greenhouse`, `lever`, `rippling`, `ashby`) and raw writes via `dbio` |
| `staging` | live | `ingestion`, `raw_*` bronze tables | Normalized, deduplicated `staging_postings` & DQ checks (`data_quality_checks.py`) |
| `warehouse` | live | `staging` | Dimensions (SCD2 `dim_company`), `fact_job_posting`, `fact_job_posting_archive`, `job_posting_detail`, `cold_storage_archive` |
| `marts` | live | `warehouse` | 11 analytical SQL views (`mart_*`) and atomic view refresh |
| `orchestration` | live | `ingestion`, `staging`, `warehouse`, `marts` | `run_pipeline.py`, `apply_schema.py`, `archive_encoder.py` (gzip+b64 DB & `.jsonl.gz`), `cleanup_raw_tables` |
| `export` | live | `marts`, `config/` | Excel tracker (`export_tracker.py`) and GitHub Pages JSON snapshot (`export_static_site.py`) |
| `app` | live | `dbio`, `marts`, `export`, `orchestration`, `config/` | `cli.py` (`job-market-pulse`), `Home.py`, 5 Streamlit pages, `crud.py` |
| `site` | live | `export/export_static_site.py` | Static GitHub Pages dashboard (`site/index.html`) deployed via `.github/workflows/deploy_pages.yml` |
| `config` | live | None | Curated public company boards (`companies.yaml`), `enterprise_portals.yaml`, `profile.yaml` |
| `tests` | live | All modules | 92 automated unit and end-to-end DuckDB integration tests |
| `docs` | live | All modules | In-repo flow (`architecture.md`, `modules.md`, `screenshots/`) & master suite (`../../docs/`) |
