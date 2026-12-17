"""Cold storage archival encoder for Job Market Pulse.

Extracts outdated and stale postings (closing_date passed or unseen > retention_days),
compresses full payloads (descriptions, URLs, metadata) with gzip+base64 into the
persistent `cold_storage_archive` database table (plus local exports/*.jsonl.gz),
retains lean metadata in `fact_job_posting_archive` for longitudinal SQL marts,
and purges heavy active records from `fact_job_posting`, `job_posting_detail`,
and `fact_posting_skill_mention`.
"""

import base64
import gzip
import io
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dbio import insert_rows, query_rows, run_sql
from dbio.duckdb_io import get_exports_dir

logger = logging.getLogger(__name__)

EXPORTS_DIR = Path(__file__).parents[1] / "exports"
ENCODED_ARCHIVE_PATH = EXPORTS_DIR / "archived_postings_encoded.jsonl.gz"
ENCODED_ARCHIVE_JSONL = EXPORTS_DIR / "archived_postings_encoded.jsonl"


def _archive_paths() -> tuple[Path, Path, Path]:
    exp_dir = get_exports_dir()
    return (
        exp_dir,
        exp_dir / "archived_postings_encoded.jsonl.gz",
        exp_dir / "archived_postings_encoded.jsonl",
    )


def _ensure_archive_tables() -> None:
    """Ensure cold_storage_archive exists even on databases provisioned before v0.2."""
    run_sql(
        """
        CREATE TABLE IF NOT EXISTS cold_storage_archive (
          posting_id STRING NOT NULL,
          archived_at TIMESTAMP NOT NULL,
          archive_reason STRING NOT NULL,
          payload_gz_b64 STRING NOT NULL
        )
        """
    )
    for col_ddl in (
        "ALTER TABLE fact_job_posting_archive ADD COLUMN is_fresher BOOLEAN",
        "ALTER TABLE fact_job_posting_archive ADD COLUMN experience_level STRING",
    ):
        try:
            run_sql(col_ddl)
        except Exception:
            pass


def _encode_posting(row: dict[str, Any], reason: str = "STALE_RETENTION") -> dict[str, Any]:
    """Serialize all attributes and generate a compact encoded verification token."""
    clean_row: dict[str, Any] = {}
    for k, v in row.items():
        clean_row[k] = v.isoformat() if hasattr(v, "isoformat") else v

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    clean_row["archived_at"] = now_iso
    clean_row["archive_reason"] = reason

    payload_sig = f"{clean_row.get('posting_id')}|{clean_row.get('role_family')}|{clean_row.get('last_seen_at')}"
    clean_row["_encoded_token"] = base64.b64encode(payload_sig.encode("utf-8")).decode("ascii")
    return clean_row


def _compress_payload(record: dict[str, Any]) -> str:
    raw_bytes = json.dumps(record, separators=(",", ":")).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, compresslevel=9)
    return base64.b64encode(gz_bytes).decode("ascii")


def _decompress_payload(payload_gz_b64: str) -> dict[str, Any]:
    gz_bytes = base64.b64decode(payload_gz_b64.encode("ascii"))
    raw_bytes = gzip.decompress(gz_bytes)
    return json.loads(raw_bytes.decode("utf-8"))


def _get_db_archived_ids() -> set[str]:
    try:
        rows = query_rows("SELECT posting_id FROM cold_storage_archive")
        return {r["posting_id"] for r in rows if r.get("posting_id")}
    except Exception:
        return set()


def _get_local_archived_ids() -> set[str]:
    _, gz_path, _ = _archive_paths()
    if not gz_path.exists():
        return set()
    archived_ids: set[str] = set()
    try:
        with gzip.open(gz_path, "rt", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    item = json.loads(line)
                    pid = item.get("posting_id")
                    if pid:
                        archived_ids.add(pid)
    except Exception as exc:
        logger.warning("Failed reading local encoded archive: %s", exc)
    return archived_ids


def get_existing_archived_ids() -> set[str]:
    """Return archived posting IDs from persistent DB cold storage and local archive."""
    return _get_db_archived_ids() | _get_local_archived_ids()


def encode_and_purge_outdated_postings(retention_days: int = 7) -> dict[str, Any]:
    """Compress stale postings into DB + local cold storage, retain lean SQL archive, and purge live tables."""
    if retention_days <= 0:
        raise ValueError(f"retention_days must be positive; got {retention_days}")

    _ensure_archive_tables()
    exp_dir, gz_path, jsonl_path = _archive_paths()
    exp_dir.mkdir(parents=True, exist_ok=True)

    db_existing_pids = _get_db_archived_ids()
    local_existing_pids = _get_local_archived_ids()

    fetch_sql = f"""
    SELECT
      f.posting_id,
      f.job_title,
      f.role_family,
      c.company_name,
      l.location_normalized AS location,
      f.source_id,
      f.date_posted,
      f.closing_date,
      f.first_seen_at,
      f.last_seen_at,
      f.is_incomplete,
      d.salary_min,
      d.salary_max,
      d.currency,
      d.employment_type,
      d.posting_url,
      d.apply_url,
      d.description,
      d.is_fresher,
      d.experience_level
    FROM fact_job_posting f
    LEFT JOIN dim_company c ON c.company_id = f.company_id AND c.is_current = TRUE
    LEFT JOIN dim_location l ON l.location_id = f.location_id
    LEFT JOIN job_posting_detail d ON d.posting_id = f.posting_id
    WHERE (f.closing_date < CURRENT_DATE()
           OR f.last_seen_at < CURRENT_TIMESTAMP() - INTERVAL {retention_days} DAY)
    """
    stale_facts = query_rows(fetch_sql)

    db_rows_to_insert: list[dict[str, Any]] = []
    local_records_to_append: list[dict[str, Any]] = []
    pids_to_purge: list[str] = []

    for row in stale_facts:
        pid = row.get("posting_id")
        if not pid:
            continue
        pids_to_purge.append(pid)
        reason = "NO_LONGER_SEEN" if not row.get("closing_date") else "DATE_PASSED"
        encoded = _encode_posting(row, reason=reason)
        if pid not in db_existing_pids:
            db_rows_to_insert.append(
                {
                    "posting_id": pid,
                    "archived_at": encoded["archived_at"],
                    "archive_reason": reason,
                    "payload_gz_b64": _compress_payload(encoded),
                }
            )
            db_existing_pids.add(pid)
        if pid not in local_existing_pids:
            local_records_to_append.append(encoded)
            local_existing_pids.add(pid)

    if db_rows_to_insert:
        insert_rows("cold_storage_archive", db_rows_to_insert)
        logger.info("Compressed and stored %d postings into cold_storage_archive", len(db_rows_to_insert))

    if local_records_to_append:
        with gzip.open(gz_path, "at", encoding="utf-8") as gz_f:
            for item in local_records_to_append:
                gz_f.write(json.dumps(item) + "\n")
        with open(jsonl_path, "a", encoding="utf-8") as jsonl_f:
            for item in local_records_to_append:
                jsonl_f.write(json.dumps(item) + "\n")
        logger.info("Appended %d encoded postings to %s", len(local_records_to_append), gz_path)

    purged_count = len(pids_to_purge)
    if pids_to_purge:
        # Preserve lean metadata in fact_job_posting_archive so longitudinal SQL marts
        # (seasonality, role market, longevity, salary summary, source quality) remain complete.
        run_sql(
            f"""
            INSERT INTO fact_job_posting_archive (
              posting_id, company_id, location_id, source_id, job_title, role_family,
              date_posted, closing_date, first_seen_at, last_seen_at, is_incomplete,
              archived_at, archive_reason, is_fresher, experience_level
            )
            SELECT
              f.posting_id,
              f.company_id,
              f.location_id,
              f.source_id,
              f.job_title,
              f.role_family,
              f.date_posted,
              f.closing_date,
              f.first_seen_at,
              f.last_seen_at,
              f.is_incomplete,
              CURRENT_TIMESTAMP() AS archived_at,
              CASE
                WHEN f.closing_date IS NOT NULL AND f.closing_date < CURRENT_DATE() THEN 'DATE_PASSED'
                ELSE 'NO_LONGER_SEEN'
              END AS archive_reason,
              COALESCE(d.is_fresher, FALSE) AS is_fresher,
              COALESCE(d.experience_level, 'UNSPECIFIED') AS experience_level
            FROM fact_job_posting f
            LEFT JOIN job_posting_detail d ON d.posting_id = f.posting_id
            WHERE (f.closing_date < CURRENT_DATE()
                   OR f.last_seen_at < CURRENT_TIMESTAMP() - INTERVAL {retention_days} DAY)
              AND f.posting_id NOT IN (SELECT posting_id FROM fact_job_posting_archive)
            """
        )

        # Purge stale rows from live active tables and heavy detail/skill tables
        run_sql(
            f"""
            DELETE FROM fact_job_posting
            WHERE closing_date < CURRENT_DATE()
               OR last_seen_at < CURRENT_TIMESTAMP() - INTERVAL {retention_days} DAY
            """
        )
        run_sql(
            """
            DELETE FROM job_posting_detail
            WHERE posting_id NOT IN (SELECT posting_id FROM fact_job_posting)
            """
        )
        run_sql(
            """
            DELETE FROM fact_posting_skill_mention
            WHERE posting_id NOT IN (SELECT posting_id FROM fact_job_posting)
            """
        )

    total_archived = len(db_existing_pids | local_existing_pids)
    logger.info(
        "Archived %d postings (compressed in DB + local) and purged %d stale active rows",
        len(db_rows_to_insert),
        purged_count,
    )
    return {
        "encoded_count": len(db_rows_to_insert) or len(local_records_to_append),
        "purged_count": purged_count,
        "archive_file": str(gz_path),
        "total_archived_offline": total_archived,
    }


def load_encoded_archived_postings(limit: int = 100) -> list[dict[str, Any]]:
    """Read and decompress archived postings from DB cold storage, merging any local archive records."""
    postings: list[dict[str, Any]] = []
    seen_pids: set[str] = set()

    try:
        db_rows = query_rows(
            f"""
            SELECT posting_id, payload_gz_b64
            FROM cold_storage_archive
            ORDER BY archived_at DESC
            LIMIT {int(limit)}
            """
        )
        for row in db_rows:
            try:
                item = _decompress_payload(row["payload_gz_b64"])
                pid = item.get("posting_id")
                if pid and pid not in seen_pids:
                    seen_pids.add(pid)
                    postings.append(item)
            except Exception as exc:
                logger.warning("Failed decompressing cold_storage_archive row %s: %s", row.get("posting_id"), exc)
    except Exception as exc:
        logger.debug("cold_storage_archive not queried: %s", exc)

    if len(postings) < limit:
        _, gz_path, _ = _archive_paths()
        if gz_path.exists():
            try:
                with gzip.open(gz_path, "rt", encoding="utf-8") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        item = json.loads(line)
                        pid = item.get("posting_id")
                        if pid and pid not in seen_pids:
                            seen_pids.add(pid)
                            postings.append(item)
                            if len(postings) >= limit:
                                break
            except Exception as exc:
                logger.error("Error loading local encoded archived postings: %s", exc)

    return postings[:limit]


def export_cold_archive_gz_bytes(limit: int = 5000) -> bytes:
    """Build a downloadable .jsonl.gz payload from persistent DB cold storage + local archive."""
    items = load_encoded_archived_postings(limit=limit)
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as gz_f:
        for item in items:
            gz_f.write((json.dumps(item) + "\n").encode("utf-8"))
    return buf.getvalue()
