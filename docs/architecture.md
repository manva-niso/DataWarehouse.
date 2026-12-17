# Pipeline Architecture & Data Flow

> This document defines the end-to-end data pipeline flow, medallion architecture layers, and technical sequence for **Job Market Pulse**.
> For the enterprise scaling plan, engineering roadmap, and interview prep docs, see the root documentation directory: [`../../docs/`](../../docs/).

---

## 1. Medallion Lakehouse Architecture Flow

The pipeline ingests semi-structured job postings from multiple ATS APIs, lands them untouched in an append-only Delta Lake bronze layer, normalizes and deduplicates them in silver staging, loads an analytical star schema with SCD2 in gold, and surfaces curated business marts for downstream consumers.

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                                 EXTERNAL ATS SOURCES                                    │
│   Adzuna REST API   │   Greenhouse ATS   │   Lever ATS   │   Ashby ATS   │  Rippling   │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │ (Python extractors: requests, backoff, jitter)
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                              BRONZE LAYER (Delta Lake)                                 │
│   raw_adzuna       │   raw_greenhouse   │   raw_lever   │   raw_ashby   │ raw_rippling │
│   - Untouched JSON payloads                                                            │
│   - Append-only immutable landing zone                                                 │
│   - Run-scoped metadata (run_id, ingested_at, source_status)                           │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │ (SQL / PySpark staging transformations)
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                              SILVER LAYER (Delta Lake)                                 │
│   staging_postings_normalized                                                          │
│   - Schema conformance: maps differing ATS fields to uniform canonical shape           │
│   - Date/salary parsing, role_family extraction (DE, DA, DS, SWE, BI)                 │
│                                           │
│   staging_postings (Deduplicated)                                                      │
│   - Cross-source composite dedup: normalized(company) + normalized(title) + location  │
│   - Earliest first_seen_at preserved; latest last_seen_at updated                      │
│   - Data quality validations (null checks, valid dates, non-empty titles)              │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │ (Dimensional modeling: Facts & Dimensions)
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                               GOLD LAYER (Star Schema)                                 │
│   Dimensions:                                                                          │
│   - dim_company (SCD Type 2: tracks historical company name/size changes)              │
│   - dim_location, dim_skill, dim_date, dim_source                                      │
│                                                                                        │
│   Fact Tables:                                                                         │
│   - fact_job_posting (lean fact table with surrogate keys, role_family, dates)        │
│   - fact_posting_skill_mention (posting-to-skill bridge for analytics)                 │
│   - job_posting_detail (descriptions, URLs, salaries, employment types)                │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │ (Analytical SQL views)
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                           MARTS LAYER (Semantic Views)                                 │
│   mart_application_tracker │ mart_skill_demand_trend │ mart_hiring_velocity          │
│   mart_company_activity    │ mart_role_market        │ mart_salary_summary           │
└─────────────────────┬─────────────────────────────┬────────────────────────────────────┘
                      │                             │
                      ▼                             ▼
┌───────────────────────────────────────────┐ ┌──────────────────────────────────────────┐
│      STREAMLIT INTELLIGENCE APP           │ │      ANALYTICS & EXPORT ENGINE           │
│ - Live job search, filters & matching     │ │ - Automated Excel application tracker    │
│ - Kanban application lifecycle tracking   │ │ - Power BI & Tableau warehouse marts    │
│ - Candidate profile skill alignment       │ │ - Headless SQL queries via dbio driver   │
└───────────────────────────────────────────┘ └──────────────────────────────────────────┘
```

---

## 2. End-to-End Execution Sequence Diagram

The following sequence diagram traces the complete lifecycle of a single pipeline execution run from trigger to downstream consumption:

```mermaid
sequenceDiagram
    autonumber
    actor User as Engineer / Cron
    participant Orch as run_pipeline.py<br/>(Orchestrator)
    participant Lock as pipeline_run_log<br/>(File Lock & Audit)
    participant Ext as Extractors<br/>(Adzuna, Greenhouse, Lever, Ashby, Rippling)
    participant Bronze as Delta Bronze<br/>(raw_* tables)
    participant Silver as Delta Silver<br/>(staging_postings)
    participant Gold as Delta Gold<br/>(dim_* & fact_*)
    participant Marts as Analytical Marts<br/>(mart_* views)
    participant App as Streamlit Cloud<br/>& Excel Export

    User->>Orch: Trigger pipeline execution
    Orch->>Lock: Acquire run lock (prevent concurrent runs)
    Lock-->>Orch: Lock acquired (run_id generated)

    rect rgb(235, 245, 255)
        Note over Orch,Bronze: Ingestion Phase (Bronze)
        par Extract from APIs
            Orch->>Ext: fetch_adzuna_jobs()
            Orch->>Ext: fetch_greenhouse_jobs(tokens)
            Orch->>Ext: fetch_lever_jobs(slugs)
            Orch->>Ext: fetch_ashby_jobs(slugs)
            Orch->>Ext: fetch_rippling_jobs(slugs)
        end
        Ext->>Bronze: Write raw payloads (append-only JSON)
        Bronze-->>Orch: Payload counts logged
    end

    rect rgb(240, 255, 240)
        Note over Orch,Silver: Staging Phase (Silver)
        Orch->>Silver: Execute 01_normalize_postings.sql
        Note over Silver: Parse source-specific fields & extract role_family
        Orch->>Silver: Execute 02_deduplicate.sql
        Note over Silver: Deduplicate across sources via composite natural key
        Orch->>Silver: run_data_quality_checks.py
        Silver-->>Orch: 0 critical rule failures (data quality verified)
    end

    rect rgb(255, 250, 235)
        Note over Orch,Gold: Warehouse Loading Phase (Gold)
        Orch->>Gold: load_dimensions.sql
        Note over Gold: Upsert dim_company (SCD Type 2), dim_location, dim_skill
        Orch->>Gold: load_facts.sql
        Note over Gold: MERGE into fact_job_posting & job_posting_detail
    end

    rect rgb(245, 240, 255)
        Note over Orch,Marts: Semantic Marts Phase
        Orch->>Marts: Re-materialize / refresh analytical mart views
        Marts-->>Orch: 11 views active & verified
    end

    Orch->>Lock: Release run lock & write pipeline_run_log (SUCCESS)

    rect rgb(255, 240, 245)
        Note over Marts,App: Presentation & Consumption
        App->>Marts: Query mart_application_tracker & mart_job_match
        App-->>User: Display interactive Streamlit dashboard & export Excel
    end
```

---

## 3. Data Contracts & Table Layers

| Layer | Object Name | Type | Key Responsibility |
| :--- | :--- | :--- | :--- |
| **Bronze** | `raw_greenhouse`, `raw_lever`, `raw_adzuna`, `raw_ashby`, `raw_rippling` | Delta Table (Append-only) | Stores untouched REST API response payloads and sync timestamps. |
| **Silver** | `staging_postings_normalized` | Staging Table / View | Standardizes field names, casts date formats, parses salaries, classifies `role_family`. |
| **Silver** | `staging_postings` | Staging Table | Cross-source deduplication on `normalized(company) + normalized(title) + location`. |
| **Gold** | `dim_company` | Dimension (SCD2) | Tracks company metadata with `valid_from`, `valid_to`, and `is_current` flags. |
| **Gold** | `fact_job_posting` | Fact Table | Lean transactional fact table holding active job postings and surrogate foreign keys. |
| **Gold** | `job_posting_detail` | Gold Table | Full job descriptions, application URLs, structured salary ranges, and employment types. |
| **Gold** | `fact_job_posting_archive` | Archive Metadata Table | Retains lean historical metadata (`is_fresher`, `experience_level`, dates) so longitudinal SQL marts preserve full coverage. |
| **Gold** | `cold_storage_archive` | Compressed Archive Table | Stores gzip-compressed Base64 JSON payloads persistently in DB alongside local `exports/*.jsonl.gz`. |
| **Marts** | `mart_application_tracker` | Analytical View | Primary consumable view for job applications, status lifecycles, and interview notes. |
| **Marts** | `mart_skill_demand_trend` | Analytical View | Skill frequency trends over rolling 7-day, 30-day, and 90-day time windows. |
| **Marts** | `mart_hiring_velocity` | Analytical View | Measures new postings per company per week to detect active hiring spikes. |
