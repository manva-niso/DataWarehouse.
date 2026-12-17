import gzip
import json
from pathlib import Path

from dbio import ensure_initialized, query_rows, run_sql, run_sql_script
from ingestion.bigquery_io import write_to_bigquery_raw
from marts.refresh import refresh_mart_views
from orchestration.archive_encoder import (
    encode_and_purge_outdated_postings,
    export_cold_archive_gz_bytes,
    get_existing_archived_ids,
    load_encoded_archived_postings,
)
from orchestration.run_pipeline import cleanup_raw_tables
from warehouse.loaders import load_dim_company, load_fact_job_posting, load_user_profile


def test_cold_storage_persists_in_db_and_marts_retain_archived_history(monkeypatch, tmp_path):
    exports_dir = tmp_path / "exports"
    monkeypatch.setenv("DB_BACKEND", "duckdb")
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "arc.duckdb"))
    monkeypatch.setenv("JMP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JMP_EXPORTS_DIR", str(exports_dir))

    ensure_initialized()

    # Ingest a fresher-eligible posting and mark it stale (>7 days old)
    write_to_bigquery_raw(
        "greenhouse",
        [
            {
                "id": 999,
                "title": "Data Engineer Intern",
                "company_name": "Acme",
                "company_display_name": "Acme",
                "location": {"name": "Bengaluru"},
                "first_published": "2026-01-15T08:00:00Z",
                "application_deadline": "2026-02-01",
                "content": "Fresher SQL and Python internship.",
                "absolute_url": "https://example.com/999",
            }
        ],
        "run-old",
    )

    staging_dir = Path(__file__).parents[2] / "staging"
    for sql_file in sorted(staging_dir.glob("*.sql")):
        run_sql_script(sql_file.read_text(encoding="utf-8"))

    load_dim_company()
    load_fact_job_posting()
    load_user_profile()
    refresh_mart_views()

    # Archive & purge stale posting
    res = encode_and_purge_outdated_postings(retention_days=7)
    assert res["encoded_count"] == 1
    assert res["purged_count"] == 1

    # Active heavy tables are purged
    assert query_rows("SELECT COUNT(*) AS n FROM fact_job_posting")[0]["n"] == 0
    assert query_rows("SELECT COUNT(*) AS n FROM job_posting_detail")[0]["n"] == 0

    # Lean metadata stays in fact_job_posting_archive so longitudinal marts stay complete
    arc_rows = query_rows("SELECT posting_id, is_fresher FROM fact_job_posting_archive")
    assert len(arc_rows) == 1
    assert arc_rows[0]["is_fresher"] is True

    season_rows = query_rows("SELECT SUM(posting_count) AS total, SUM(fresher_postings_count) AS fresh FROM mart_posting_seasonality")
    assert season_rows[0]["total"] == 1
    assert season_rows[0]["fresh"] == 1

    # Simulate ephemeral container restart by deleting local exports/*.jsonl.gz
    gz_file = exports_dir / "archived_postings_encoded.jsonl.gz"
    assert gz_file.exists()
    gz_file.unlink()
    assert not gz_file.exists()

    # Cold-storage archive is still intact in DB and fully recoverable
    assert "greenhouse-999" in get_existing_archived_ids()
    recovered = load_encoded_archived_postings(limit=10)
    assert len(recovered) == 1
    assert recovered[0]["posting_id"] == "greenhouse-999"
    assert "Fresher SQL and Python internship." in recovered[0]["description"]

    # Streamed .jsonl.gz download works purely from DB cold storage
    streamed = export_cold_archive_gz_bytes()
    lines = gzip.decompress(streamed).decode("utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["posting_id"] == "greenhouse-999"

    # Raw bronze cleanup runs cleanly on DuckDB
    run_sql("UPDATE raw_greenhouse SET ingested_at = TIMESTAMP '2025-01-01 00:00:00'")
    deleted = cleanup_raw_tables(retention_days=30)
    assert deleted["raw_greenhouse"] == 1
