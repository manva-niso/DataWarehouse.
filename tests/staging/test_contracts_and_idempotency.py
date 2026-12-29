"""Contract and safety tests for Job Market Pulse DQ rules and SQL marts."""

from pathlib import Path

from staging.data_quality_checks import RULES

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_required_dq_rules_present():
    names = {rule["rule_name"] for rule in RULES}
    assert {
        "duplicate_posting_ids",
        "null_required_fields",
        "future_date_posted",
        "zero_postings",
    }.issubset(names)


def test_zero_expected_rules_define_valid_sql():
    for rule in RULES:
        assert isinstance(rule["sql"], str) and rule["sql"].strip().upper().startswith("SELECT")
        assert rule["expected"] in (0, None)


def test_sql_marts_exist_and_avoid_destructive_db_drops():
    mart_files = sorted((REPO_ROOT / "marts").glob("mart_*.sql"))
    assert len(mart_files) >= 11
    for path in mart_files:
        text = path.read_text(encoding="utf-8").upper()
        assert "DROP DATABASE" not in text
        assert "SELECT" in text
