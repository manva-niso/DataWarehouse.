from datetime import date
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app.crud import (
    add_note,
    delete_note,
    get_notes,
    get_profile,
    hide_job,
    save_job,
    unhide_job,
    update_note,
    upsert_profile,
)
from dbio import ensure_initialized, get_backend, query_rows, run_sql_script
from export.export_tracker import export_tracker_to_excel
from ingestion.bigquery_io import write_to_bigquery_raw
from marts.refresh import refresh_mart_views
from staging.data_quality_checks import run_data_quality_checks
from warehouse.loaders import load_dim_company, load_fact_job_posting, load_user_profile


def test_get_backend_defaults_to_duckdb_without_databricks_creds(monkeypatch, tmp_path):
    monkeypatch.delenv("DB_BACKEND", raising=False)
    monkeypatch.delenv("DATABRICKS_HOST", raising=False)
    monkeypatch.delenv("DATABRICKS_HTTP_PATH", raising=False)
    monkeypatch.delenv("DATABRICKS_TOKEN", raising=False)
    with patch("dbio.load_dotenv"):
        assert get_backend() == "duckdb"


def test_get_backend_detects_placeholder_as_duckdb(monkeypatch):
    monkeypatch.delenv("DB_BACKEND", raising=False)
    monkeypatch.setenv("DATABRICKS_HOST", "dbc-your-id.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_HTTP_PATH", "/sql/1.0/warehouses/your-warehouse-id")
    monkeypatch.setenv("DATABRICKS_TOKEN", "dapi_your_access_token")
    with patch("dbio.load_dotenv"):
        assert get_backend() == "duckdb"


def test_get_backend_falls_back_to_duckdb_on_invalid_databricks_token(monkeypatch):
    from dbio import get_backend_notice, reset_backend_cache

    reset_backend_cache()
    monkeypatch.delenv("DB_BACKEND", raising=False)
    monkeypatch.setenv("DATABRICKS_HOST", "dbc-real.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_HTTP_PATH", "/sql/1.0/warehouses/abc123")
    monkeypatch.setenv("DATABRICKS_TOKEN", "dapi_expired_token")
    try:
        with patch("dbio.load_dotenv"), patch(
            "dbio._databricks.query_rows",
            side_effect=RuntimeError("Invalid access token"),
        ):
            assert get_backend() == "duckdb"
            notice = get_backend_notice()
            assert notice and "Invalid access token" in notice
    finally:
        reset_backend_cache()


def test_full_end_to_end_pipeline_and_crud_on_duckdb(monkeypatch, tmp_path):
    db_file = tmp_path / "test_jmp.duckdb"
    monkeypatch.setenv("DB_BACKEND", "duckdb")
    monkeypatch.setenv("DUCKDB_PATH", str(db_file))
    monkeypatch.setenv("JMP_DATA_DIR", str(tmp_path))

    # 1. Auto-bootstrap schema and marts on fresh DB (zero dummy rows)
    assert ensure_initialized() is True
    assert ensure_initialized() is False
    assert query_rows("SELECT COUNT(*) AS n FROM fact_job_posting")[0]["n"] == 0

    # 2. Insert realistic payloads across all 5 sources
    write_to_bigquery_raw(
        "adzuna",
        [
            {
                "id": "ad1",
                "title": "Junior Data Engineer",
                "company": {"display_name": "Acme Data"},
                "location": {"display_name": "Bengaluru, India"},
                "created": "2026-12-01T10:00:00Z",
                "description": "SQL, Python, Spark, and Databricks experience. 0-1 years experience.",
                "redirect_url": "https://example.com/ad1",
                "salary_min": 800000,
                "salary_max": 1200000,
                "salary_currency": "INR",
                "contract_time": "full_time",
            }
        ],
        "run-1",
    )
    write_to_bigquery_raw(
        "greenhouse",
        [
            {
                "id": 1001,
                "title": "Senior Analytics Engineer",
                "company_name": "Stripe",
                "company_display_name": "Stripe",
                "location": {"name": "Remote"},
                "first_published": "2026-12-05T09:00:00Z",
                "application_deadline": None,
                "content": "<p>Build dbt and Snowflake pipelines with 5+ years of experience.</p>",
                "absolute_url": "https://example.com/gh1001",
            }
        ],
        "run-1",
    )
    write_to_bigquery_raw(
        "lever",
        [
            {
                "id": "lv1",
                "text": "Data Analyst Intern",
                "company": "Cred",
                "company_display_name": "CRED",
                "categories": {"location": "Bengaluru", "commitment": "Internship"},
                "createdAt": 1764547200000,
                "closedAt": None,
                "descriptionPlain": "Fresher friendly role using SQL, Tableau, and Power BI.",
                "hostedUrl": "https://example.com/lv1",
                "applyUrl": "https://example.com/lv1/apply",
            }
        ],
        "run-1",
    )
    write_to_bigquery_raw(
        "rippling",
        [
            {
                "uuid": "rp1",
                "name": "Business Intelligence Engineer",
                "companyName": "Gather",
                "company_display_name": "Gather",
                "workLocations": ["Remote"],
                "createdOn": "2026-12-08T12:00:00Z",
                "description": {"role": "Looker, SQL, and Airflow dashboards."},
                "url": "https://example.com/rp1",
            }
        ],
        "run-1",
    )
    write_to_bigquery_raw(
        "ashby",
        [
            {
                "id": "as1",
                "title": "Machine Learning Engineer",
                "company_display_name": "Sarvam AI",
                "location": "Bengaluru",
                "publishedAt": "2026-12-10T08:00:00Z",
                "descriptionPlain": "Python, PySpark, and Docker for LLM pipelines.",
                "jobUrl": "https://example.com/as1",
                "applyUrl": "https://example.com/as1/apply",
                "employmentType": "FullTime",
            }
        ],
        "run-1",
    )

    # 3. Run staging -> DQ -> warehouse -> marts
    staging_dir = Path(__file__).parents[2] / "staging"
    for sql_file in sorted(staging_dir.glob("*.sql")):
        run_sql_script(sql_file.read_text(encoding="utf-8"))

    failed_dq = run_data_quality_checks("run-1")
    assert failed_dq == 0

    load_dim_company()
    load_fact_job_posting()
    load_user_profile()
    refresh_mart_views()

    assert query_rows("SELECT COUNT(*) AS n FROM fact_job_posting")[0]["n"] == 5

    # 4. Verify all 11 mart views execute cleanly and return expected shapes
    marts = [
        "mart_skill_demand_trend",
        "mart_hiring_velocity",
        "mart_company_activity",
        "mart_application_tracker",
        "mart_job_match",
        "mart_role_market",
        "mart_posting_seasonality",
        "mart_salary_summary",
        "mart_source_quality",
        "mart_application_funnel",
        "mart_posting_longevity",
    ]
    for mart in marts:
        rows = query_rows(f"SELECT * FROM {mart}")
        assert isinstance(rows, list)
        if mart != "mart_application_funnel":
            assert len(rows) > 0, f"{mart} returned 0 rows"

    # Verify experience parsing & fresher classification in job_posting_detail
    fresher_rows = query_rows(
        "SELECT posting_id, is_fresher, experience_level FROM job_posting_detail WHERE is_fresher = TRUE"
    )
    assert len(fresher_rows) >= 2

    # 5. Test CRUD, profile update, hide/unhide, and Excel export
    save_job("adzuna-ad1")
    funnel_rows = query_rows("SELECT * FROM mart_application_funnel")
    assert len(funnel_rows) == 1

    note_id = add_note("adzuna-ad1", "Prepare Spark tuning questions")
    assert len(get_notes("adzuna-ad1")) == 1
    update_note(note_id, "Updated interview prep note")
    assert get_notes("adzuna-ad1")[0]["note"] == "Updated interview prep note"
    delete_note(note_id)
    assert get_notes("adzuna-ad1") == []

    hide_job("ashby-as1")
    assert query_rows("SELECT COUNT(*) AS n FROM mart_job_match WHERE posting_id = 'ashby-as1'")[0]["n"] == 0
    unhide_job("ashby-as1")
    assert query_rows("SELECT COUNT(*) AS n FROM mart_job_match WHERE posting_id = 'ashby-as1'")[0]["n"] == 1

    upsert_profile(
        target_roles=["DE", "DS"],
        target_skills=["SQL", "Python", "Databricks"],
        preferred_locations=["Bengaluru", "Remote"],
        remote_preference="ANY",
        min_salary=500000.0,
        currency="INR",
        seniority_level="ENTRY",
    )
    prof = get_profile()
    assert prof["target_roles"] == ["DE", "DS"]
    assert prof["min_salary"] == 500000.0

    xlsx_path = tmp_path / "tracker.xlsx"
    export_tracker_to_excel(str(xlsx_path))
    assert xlsx_path.exists() and xlsx_path.stat().st_size > 0
