from unittest.mock import patch

from app.cli import main


def test_cli_init_only_bootstraps_duckdb(monkeypatch, tmp_path):
    db_file = tmp_path / "cli_test.duckdb"
    monkeypatch.setenv("DUCKDB_PATH", str(db_file))
    monkeypatch.setenv("JMP_DATA_DIR", str(tmp_path))
    rc = main(["--backend", "duckdb", "--init-only"])
    assert rc == 0
    assert db_file.exists()


def test_cli_build_site_exports_json_without_launching_ui(monkeypatch, tmp_path):
    db_file = tmp_path / "cli_site.duckdb"
    monkeypatch.setenv("DUCKDB_PATH", str(db_file))
    monkeypatch.setenv("JMP_DATA_DIR", str(tmp_path))
    with patch("export.export_static_site.export_static_site", return_value=tmp_path / "dashboard.json") as mock_exp:
        rc = main(["--backend", "duckdb", "--build-site", "--no-ui"])
    assert rc == 0
    mock_exp.assert_called_once()


def test_cli_launches_streamlit_by_default(monkeypatch, tmp_path):
    db_file = tmp_path / "cli_ui.duckdb"
    monkeypatch.setenv("DUCKDB_PATH", str(db_file))
    monkeypatch.setenv("JMP_DATA_DIR", str(tmp_path))
    with patch("app.cli._launch_streamlit", return_value=0) as mock_launch:
        rc = main(["--backend", "duckdb", "--port", "8600"])
    assert rc == 0
    mock_launch.assert_called_once_with(port=8600, address="127.0.0.1")
