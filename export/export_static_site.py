"""Export live warehouse marts and job postings into static JSON for GitHub Pages.

Reads exclusively from real warehouse tables/marts via dbio (DuckDB or
Databricks) and config/enterprise_portals.yaml. Never fabricates dummy data.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

import yaml

from dbio import ensure_initialized, get_backend, query_rows

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SITE_DATA_DIR = PROJECT_ROOT / "site" / "data"


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    return str(obj)


def _safe_query(sql: str) -> list[dict[str, Any]]:
    try:
        return query_rows(sql)
    except Exception as exc:
        logger.warning("Query skipped during static export: %s", exc)
        return []


def _load_enterprise_portals() -> dict[str, Any]:
    portal_path = PROJECT_ROOT / "config" / "enterprise_portals.yaml"
    if not portal_path.is_file():
        return {}
    with open(portal_path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("enterprise_categories", {}) or {}


def build_dashboard_payload(job_limit: int = 2000) -> dict[str, Any]:
    """Build the complete static dashboard JSON payload from live warehouse data."""
    ensure_initialized()

    live_cnt = (_safe_query("SELECT COUNT(*) AS n FROM fact_job_posting") or [{"n": 0}])[0]["n"]
    comp_cnt = (
        _safe_query("SELECT COUNT(DISTINCT company_name) AS n FROM dim_company WHERE is_current = TRUE")
        or [{"n": 0}]
    )[0]["n"]
    skill_cnt = (_safe_query("SELECT COUNT(*) AS n FROM dim_skill") or [{"n": 0}])[0]["n"]
    fresher_cnt = (
        _safe_query("SELECT COUNT(*) AS n FROM job_posting_detail WHERE is_fresher = TRUE")
        or [{"n": 0}]
    )[0]["n"]

    jobs = _safe_query(
        f"""
        SELECT
          t.posting_id,
          t.company_name,
          t.job_title,
          t.role_family,
          t.location,
          t.date_posted,
          t.is_likely_closed,
          d.salary_min,
          d.salary_max,
          d.currency,
          d.employment_type,
          d.posting_url,
          d.apply_url,
          d.min_years_exp,
          d.max_years_exp,
          d.is_fresher,
          d.experience_level,
          SUBSTR(COALESCE(d.description, ''), 1, 500) AS description_preview,
          m.matched_skills
        FROM mart_application_tracker t
        LEFT JOIN job_posting_detail d ON d.posting_id = t.posting_id
        LEFT JOIN mart_job_match m ON m.posting_id = t.posting_id
        ORDER BY t.date_posted DESC, t.posting_id DESC
        LIMIT {int(job_limit)}
        """
    )

    skill_demand = _safe_query(
        """
        SELECT skill_name, SUM(postings_mentioning_skill) AS postings
        FROM mart_skill_demand_trend
        GROUP BY skill_name
        ORDER BY postings DESC
        LIMIT 25
        """
    )

    role_market = _safe_query(
        """
        SELECT role_family, year_month, total_postings, avg_salary_min, avg_salary_max
        FROM mart_role_market
        ORDER BY year_month DESC, total_postings DESC
        """
    )

    company_activity = _safe_query(
        """
        SELECT company_name, total_postings, active_postings, likely_closed_postings
        FROM mart_company_activity
        ORDER BY total_postings DESC
        LIMIT 30
        """
    )

    hiring_velocity = _safe_query(
        """
        SELECT year, month, company_name, postings_posted
        FROM mart_hiring_velocity
        ORDER BY year DESC, month DESC, postings_posted DESC
        LIMIT 120
        """
    )

    seasonality = _safe_query(
        """
        SELECT role_family, domain_name, season, quarter, posting_year,
               month_of_year, month_name, year_month, source_id,
               posting_count, fresher_postings_count
        FROM mart_posting_seasonality
        ORDER BY year_month DESC, posting_count DESC
        """
    )

    salary_summary = _safe_query(
        """
        SELECT role_family, location, source_id, currency,
               postings_with_salary, avg_salary_min, avg_salary_max
        FROM mart_salary_summary
        WHERE postings_with_salary > 0
        ORDER BY avg_salary_max DESC
        LIMIT 50
        """
    )

    source_quality = _safe_query(
        """
        SELECT source_id, total_postings, distinct_companies,
               incomplete_postings, incomplete_percentage,
               earliest_posting_date, latest_posting_date
        FROM mart_source_quality
        ORDER BY total_postings DESC
        """
    )

    longevity = _safe_query(
        """
        SELECT role_family, source_id, longevity_bracket,
               postings_count, avg_active_days, max_active_days
        FROM mart_posting_longevity
        ORDER BY postings_count DESC
        """
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "backend": get_backend(),
        "kpis": {
            "live_opportunities": int(live_cnt or 0),
            "companies_count": int(comp_cnt or 0),
            "skills_count": int(skill_cnt or 0),
            "fresher_count": int(fresher_cnt or 0),
        },
        "jobs": jobs,
        "skill_demand": skill_demand,
        "role_market": role_market,
        "company_activity": company_activity,
        "hiring_velocity": hiring_velocity,
        "seasonality": seasonality,
        "salary_summary": salary_summary,
        "source_quality": source_quality,
        "longevity": longevity,
        "enterprise_portals": _load_enterprise_portals(),
    }


def export_static_site(output_dir: Path | str | None = None, job_limit: int = 2000) -> Path:
    """Write live warehouse snapshot to `<output_dir>/dashboard.json` and return its path."""
    target_dir = Path(output_dir) if output_dir else DEFAULT_SITE_DATA_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    payload = build_dashboard_payload(job_limit=job_limit)
    out_file = target_dir / "dashboard.json"
    out_file.write_text(
        json.dumps(payload, default=_json_default, separators=(",", ":")),
        encoding="utf-8",
    )
    logger.info(
        "Exported static dashboard JSON (%d jobs) to %s",
        len(payload["jobs"]),
        out_file,
    )
    return out_file


def main() -> None:
    parser = argparse.ArgumentParser(description="Export live warehouse data for static GitHub Pages dashboard.")
    parser.add_argument("--out", default=str(DEFAULT_SITE_DATA_DIR), help="Output directory for JSON files")
    parser.add_argument("--limit", type=int, default=2000, help="Max postings to include in static explorer")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    out = export_static_site(args.out, job_limit=args.limit)
    print(f"Static dashboard data exported to {out}")


if __name__ == "__main__":
    main()
