import json
from unittest.mock import patch

from export.export_static_site import build_dashboard_payload, export_static_site
from dbio import ensure_initialized


def test_export_static_site_writes_real_empty_snapshot_without_dummy_data(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_BACKEND", "duckdb")
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "jmp.duckdb"))
    monkeypatch.setenv("JMP_DATA_DIR", str(tmp_path))

    ensure_initialized()
    out_dir = tmp_path / "site_data"
    out_file = export_static_site(out_dir)

    assert out_file.exists()
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["backend"] == "duckdb"
    assert data["kpis"]["live_opportunities"] == 0
    assert data["jobs"] == []
    assert isinstance(data["enterprise_portals"], dict)
    assert "big_tech" in data["enterprise_portals"]


def test_build_dashboard_payload_queries_marts(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_BACKEND", "duckdb")
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "jmp2.duckdb"))
    monkeypatch.setenv("JMP_DATA_DIR", str(tmp_path))

    payload = build_dashboard_payload(job_limit=50)
    assert "generated_at" in payload
    assert payload["kpis"]["skills_count"] > 0
