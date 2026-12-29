# Live Data-Quality & Pipeline Run Report

Observed end-to-end execution of the **Job Market Pulse** pipeline against live APIs into an isolated temporary DuckDB warehouse (no Databricks or tracked database state modified).

- **Run ID:** `20261229-111622`
- **Timestamp:** `2026-12-29`
- **Backend:** Standalone `duckdb` *(Databricks token in `.env` returned `Invalid access token`; automatic fallback succeeded cleanly)*
- **Total Runtime:** **`103.04s`** (extract → raw → staging → dedup → DQ → warehouse → 11 marts)
- **Overall Status:** **`SUCCESS`**

---

## 1. Ingestion Summary (Live Sources)

| Source | Raw Rows | Notes / Real-World Failure Behavior |
| --- | ---: | --- |
| `adzuna` | 50 | Live query (`country=in`, `query='data engineer'`, page 1) |
| `greenhouse` | 5,711 | 24 active boards; `thoughtworks` and `postman` returned HTTP `404` (logged & skipped without aborting) |
| `lever` | 610 | 6 boards (`paytm`: 187, `meesho`: 62, `porter`: 3, `cred`: 12, `zeta`: 31, `palantir`: 315) |
| `ashby` | 989 | 11 boards (`airwallex`: 519, `ramp`: 178, `perplexity`: 153, `sarvam`: 47, `sentry`: 32, `linear`: 31, etc.) |
| `rippling` | 0 | `gather` returned HTTP `403` (logged & skipped gracefully) |
| **Total Raw** | **7,360** | **`193` duplicates removed in staging (`2.62%` dedup rate)** |

---

## 2. Warehouse & Mart Row Counts

| Layer / Table | Rows |
| --- | ---: |
| `staging_postings_normalized` | 7,360 |
| `staging_postings` (deduplicated) | 7,167 |
| `fact_job_posting` / `job_posting_detail` | 7,167 |
| `fact_posting_skill_mention` | 2,771 |
| `dim_company` | 74 |
| `dim_location` | 1,115 |
| `dim_skill` | 52 |
| `dim_source` | 5 |
| `dim_date` | 6,234 |
| `mart_hiring_velocity` | 661 |
| `mart_skill_demand_trend` | 512 |
| `mart_posting_seasonality` | 338 |
| `mart_role_market` | 200 |
| `mart_company_activity` | 74 |
| `mart_posting_longevity` / `mart_salary_summary` | 15 each |
| `mart_source_quality` | 4 |

---

## 3. Data-Quality Checks (`data_quality_log`)

| Rule Name | Status | `rows_affected` | Checked At (UTC) |
| --- | --- | ---: | --- |
| `duplicate_posting_ids` | **PASS** | 0 | `2026-12-29 11:17:42` |
| `null_required_fields` | **PASS** | 0 | `2026-12-29 11:17:42` |
| `future_date_posted` | **PASS** | 0 | `2026-12-29 11:17:42` |
| `zero_postings` | **PASS** | 7,167 | `2026-12-29 11:17:42` |

---

## 4. Observed Null Rates (`fact_job_posting`, `n = 7,167`)

| Column | Nulls | Null Rate | Interpretation |
| --- | ---: | ---: | --- |
| `date_posted` | 2 | 0.03% | Rare missing timestamp from upstream feed |
| `closing_date` | 7,166 | 99.99% | ATS APIs generally do not publish closing dates |
| All other columns | 0 | 0.0% | Fully populated |

---

## 5. Key Operational Observations
- **Graceful degradation verified:** Dead/blocked endpoints (`thoughtworks` 404, `postman` 404, `gather` 403) and an expired Databricks token did **not** abort the run.
- **Actionable maintenance:** Refresh `DATABRICKS_TOKEN` in `.env` if you want to sync to Databricks; prune or update slugs for `thoughtworks`, `postman`, and `gather`.
