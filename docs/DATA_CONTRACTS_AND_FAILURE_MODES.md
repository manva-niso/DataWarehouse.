# Data Contracts, Design Trade-Offs & Failure Modes

This document captures *why* Job Market Pulse is built this way, *where it breaks*, *how quality is measured*, and *when to scale*.

## 1. Why This Design (Trade-Offs)

| Decision | Chosen Option | Alternative Rejected | Why |
| --- | --- | --- | --- |
| **Default Storage** | Embedded **DuckDB** | Always-on Postgres/Databricks | Zero-credential local/CI runs and instant GitHub Pages export via GitHub Actions with `$0` infra cost. |
| **Layering** | Bronze → Silver → Gold + 11 Marts | Query raw API JSON directly in Streamlit | Raw ATS schemas differ wildly (Greenhouse vs. Lever vs. Ashby); silver isolates cleansing and cross-source dedup so marts stay fast and uniform. |
| **Company History** | SCD Type 2 (`scd2_company.sql`) | Overwrite in place | Preserves historical company metadata/activity across posting waves. |
| **Public Serving** | Static GitHub Pages (`12h` cron) + Streamlit Cloud | Only Streamlit Cloud | Streamlit free-tier sleeps after idle; static export guarantees `0s` cold start for recruiters. |

## 2. Where It Breaks & Real-World Failure Modes

| Failure Mode | Impact | Current Behavior / Mitigation | Next Hardening Step |
| --- | --- | --- | --- |
| **ATS schema drift** (e.g., Lever renames field) | Single board returns malformed/empty records | Extractor-level normalization + `null_required_fields` DQ rule | Per-source `pipeline_runs` table + alert if row drop `> 50%` vs. 7-day rolling median |
| **HTTP 429 / transient network error** | Partial scrape during scheduled run | `http_utils.py` retry/backoff + non-fatal zero-posting `WARN` | Export per-source failure badge onto `site/index.html` header |
| **Duplicate postings across boards** | Inflated hiring velocity | Cross-source dedup in `staging/02_deduplicate.sql` + `duplicate_posting_ids` rule | Add fuzzy title+location+company hash scoring |
| **DuckDB single-writer lock** | Concurrent writes fail under multi-user API | Works cleanly because only one batch cron writes at a time | Switch `DB_BACKEND=databricks` when concurrency or `> 10M` rows require MPP |

## 3. Quality Measurement & SLAs

- **Data quality rules (`staging/data_quality_checks.py`):** `duplicate_posting_ids == 0`, `null_required_fields == 0`, `future_date_posted == 0`, and `zero_postings` logged as `WARN` (never silently dropped).
- **Idempotency contract:** Re-running silver/gold/mart SQL against the same bronze snapshot must yield identical row counts per `posting_id` grain.
- **Freshness SLA:** GitHub Pages snapshot refreshes every **12 hours** via `.github/workflows/deploy_pages.yml`.

## 4. Scaling Trigger Points (`DuckDB` → `Databricks` / `BigQuery`)

Stay on embedded DuckDB while:
- Total active + archived rows `< 5M`
- Single batch writer (`cron` every `12h`)
- Read latency for 11 marts `< 2s`

Promote to Databricks SQL / BigQuery when:
- Multi-writer concurrent ingestion is required
- Full raw historical snapshots exceed single-node disk/memory comfort
- Team-level RBAC, column masking, or Unity Catalog lineage is needed
