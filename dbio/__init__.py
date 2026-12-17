"""Database execution layer for Job Market Pulse.

Supports two backends transparently:
- ``duckdb`` (default when Databricks credentials are absent or invalid): local
  embedded single-file DuckDB analytical warehouse with zero cloud dependencies.
- ``databricks``: remote Databricks SQL / Delta Lake warehouse via
  databricks-sql-connector.

All consumers import this package instead of touching a database driver directly.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from dbio import databricks as _databricks
from dbio import duckdb_io as _duckdb
from dbio.databricks import split_statements

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
_INIT_LOCK = threading.Lock()
_DATABRICKS_PROBE_LOCK = threading.Lock()
_DATABRICKS_FALLBACK_REASON: str | None = None
_DATABRICKS_VERIFIED: bool = False

_PLACEHOLDER_MARKERS = (
    "your-id",
    "your-warehouse-id",
    "your_access_token",
    "dapi_your",
)


def _get_setting(key: str) -> str | None:
    val = os.getenv(key)
    if val:
        return val.strip().strip('"').strip("'")
    try:
        import streamlit as st

        if hasattr(st, "secrets") and key in st.secrets:
            return str(st.secrets[key]).strip().strip('"').strip("'")
    except Exception:
        pass
    return None


def _is_configured_value(val: str | None) -> bool:
    if not val or not val.strip():
        return False
    lowered = val.strip().lower()
    return not any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def reset_backend_cache() -> None:
    """Reset cached Databricks reachability probe (e.g., after updating token)."""
    global _DATABRICKS_FALLBACK_REASON, _DATABRICKS_VERIFIED
    with _DATABRICKS_PROBE_LOCK:
        _DATABRICKS_FALLBACK_REASON = None
        _DATABRICKS_VERIFIED = False


def get_backend_notice() -> str | None:
    """Return a human-readable notice if Databricks fell back to DuckDB."""
    return _DATABRICKS_FALLBACK_REASON


def _probe_databricks() -> bool:
    """Verify Databricks connectivity/token once in auto-detect mode."""
    global _DATABRICKS_FALLBACK_REASON, _DATABRICKS_VERIFIED
    with _DATABRICKS_PROBE_LOCK:
        if _DATABRICKS_VERIFIED:
            return True
        if _DATABRICKS_FALLBACK_REASON is not None:
            return False
        try:
            _databricks.query_rows("SELECT 1 AS ok")
            _DATABRICKS_VERIFIED = True
            return True
        except Exception as exc:
            msg = str(exc).strip() or repr(exc)
            _DATABRICKS_FALLBACK_REASON = (
                f"Databricks connection failed ({msg}). "
                "Running in standalone DuckDB mode — refresh DATABRICKS_TOKEN in .env / Streamlit Secrets to reconnect."
            )
            logger.warning("%s", _DATABRICKS_FALLBACK_REASON)
            return False


def get_backend() -> str:
    """Return active warehouse backend ('duckdb' or 'databricks')."""
    load_dotenv(PROJECT_ROOT / ".env")
    explicit = (_get_setting("DB_BACKEND") or "").strip().lower()
    if explicit in ("duckdb", "databricks"):
        return explicit
    has_databricks = all(
        _is_configured_value(_get_setting(k))
        for k in ("DATABRICKS_HOST", "DATABRICKS_HTTP_PATH", "DATABRICKS_TOKEN")
    )
    if not has_databricks:
        return "duckdb"
    return "databricks" if _probe_databricks() else "duckdb"


def _driver():
    return _databricks if get_backend() == "databricks" else _duckdb


def run_sql(statement: str, parameters: dict | list | None = None) -> int:
    """Execute one SQL statement against the active backend."""
    return _driver().run_sql(statement, parameters)


def run_sql_script(script: str, parameters: dict | list | None = None) -> int:
    """Execute a multi-statement SQL script against the active backend."""
    return _driver().run_sql_script(script, parameters)


def query_rows(statement: str, parameters: dict | list | None = None) -> list[dict[str, Any]]:
    """Execute a query and return all rows as dicts keyed by column name."""
    return _driver().query_rows(statement, parameters)


def insert_rows(table: str, rows: list[dict[str, Any]]) -> int:
    """Batch-insert rows into a table on the active backend."""
    return _driver().insert_rows(table, rows)


def ensure_initialized(force: bool = False) -> bool:
    """Bootstrap schema, empty staging/warehouse tables, profile, and mart views.

    In DuckDB mode this runs automatically on first launch so the application
    works out-of-the-box with zero manual setup and zero dummy data.
    Returns True if initialization ran, False if already initialized.
    """
    if not force and get_backend() != "duckdb":
        return False

    with _INIT_LOCK:
        if not force:
            try:
                query_rows("SELECT 1 FROM mart_application_tracker LIMIT 1")
                return False
            except Exception:
                pass

        logger.info("Initializing %s warehouse schema and marts...", get_backend())
        schema_sql = (PROJECT_ROOT / "warehouse" / "schema.sql").read_text(encoding="utf-8")
        run_sql_script(schema_sql)

        staging_dir = PROJECT_ROOT / "staging"
        for sql_file in sorted(staging_dir.glob("*.sql")):
            run_sql_script(sql_file.read_text(encoding="utf-8"))

        from marts.refresh import refresh_mart_views
        from warehouse.loaders import (
            load_dim_company,
            load_fact_job_posting,
            load_user_profile,
        )

        load_dim_company()
        load_fact_job_posting()
        load_user_profile()
        refresh_mart_views()
        logger.info("Warehouse initialization complete.")
        return True


__all__ = [
    "ensure_initialized",
    "get_backend",
    "get_backend_notice",
    "insert_rows",
    "query_rows",
    "reset_backend_cache",
    "run_sql",
    "run_sql_script",
    "split_statements",
]
