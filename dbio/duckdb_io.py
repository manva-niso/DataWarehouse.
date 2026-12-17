"""DuckDB execution helpers for Job Market Pulse (zero-cloud standalone mode).

Provides a local, single-file DuckDB analytical backend with the same contract
as dbio.databricks: stateless per-call connections guarded by an in-process
lock, :name parameter binding, and list[dict] query results. Translates
Databricks SQL idioms so existing staging, warehouse, and mart SQL scripts run
identically without maintaining duplicate SQL definitions.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from dotenv import load_dotenv

if TYPE_CHECKING:
    import duckdb

from dbio.databricks import split_statements

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
_DB_LOCK = threading.RLock()
_MACROS_READY: set[str] = set()

_PLACEHOLDER_PATTERNS = ("your-id", "your-warehouse-id", "your_access_token", "dapi_your")


def _default_runtime_root() -> Path:
    """Use repo root during local dev; ~/.job-market-pulse when installed as a standalone CLI tool."""
    if (PROJECT_ROOT / "pyproject.toml").is_file() and os.access(PROJECT_ROOT, os.W_OK):
        return PROJECT_ROOT
    return Path.home() / ".job-market-pulse"


def get_data_dir() -> Path:
    """Return the runtime data directory (defaults to <repo>/data or ~/.job-market-pulse/data)."""
    load_dotenv(PROJECT_ROOT / ".env")
    override = os.getenv("JMP_DATA_DIR")
    if override:
        path = Path(override).expanduser().resolve()
    else:
        path = _default_runtime_root() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_exports_dir() -> Path:
    """Return the runtime exports directory (defaults to <repo>/exports or ~/.job-market-pulse/exports)."""
    load_dotenv(PROJECT_ROOT / ".env")
    override = os.getenv("JMP_EXPORTS_DIR")
    if override:
        path = Path(override).expanduser().resolve()
    else:
        path = _default_runtime_root() / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_duckdb_path() -> Path:
    """Return the path to the local DuckDB database file."""
    load_dotenv(PROJECT_ROOT / ".env")
    override = os.getenv("DUCKDB_PATH")
    if override:
        path = Path(override).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    return get_data_dir() / "job_market_pulse.duckdb"


def _ensure_macros(conn: Any) -> None:
    """Register Databricks-compatible scalar SQL macros in DuckDB."""
    conn.execute(
        """
        CREATE OR REPLACE MACRO get_json_object(doc, p) AS
            json_extract_string(doc, p);
        CREATE OR REPLACE MACRO to_date(val) AS
            COALESCE(
                TRY_CAST(val AS DATE),
                TRY_CAST(NULLIF(TRIM(CAST(val AS VARCHAR)), '') AS DATE)
            );
        CREATE OR REPLACE MACRO from_unixtime(secs) AS
            TO_TIMESTAMP(TRY_CAST(secs AS DOUBLE));
        CREATE OR REPLACE MACRO date_format(d, fmt) AS
            CASE
                WHEN d IS NULL THEN NULL
                WHEN fmt = 'yyyy-MM' THEN strftime(d, '%Y-%m')
                WHEN fmt = 'yyyyMMdd' THEN strftime(d, '%Y%m%d')
                WHEN fmt = 'MMMM' THEN strftime(d, '%B')
                WHEN fmt = 'EEEE' THEN strftime(d, '%A')
                ELSE CAST(d AS VARCHAR)
            END;
        """
    )


def _find_matching_paren(text: str, open_idx: int) -> int:
    """Return index of the ')' matching '(' at open_idx, respecting quotes."""
    depth = 0
    in_quote = False
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            if in_quote and i + 1 < n and text[i + 1] == "'":
                i += 2
                continue
            in_quote = not in_quote
        elif not in_quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    return -1


def _split_top_level_args(inner: str) -> list[str]:
    """Split comma-separated SQL function arguments outside nested parens/quotes."""
    args: list[str] = []
    depth = 0
    in_quote = False
    start = 0
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if ch == "'":
            if in_quote and i + 1 < n and inner[i + 1] == "'":
                i += 2
                continue
            in_quote = not in_quote
        elif not in_quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                args.append(inner[start:i].strip())
                start = i + 1
        i += 1
    tail = inner[start:].strip()
    if tail:
        args.append(tail)
    return args


def _rewrite_function_calls(sql: str, func_name: str, transformer) -> str:
    """Rewrite calls to func_name(...) outside single-quoted string literals."""
    pattern = re.compile(rf"\b{func_name}\s*\(", re.IGNORECASE)
    out: list[str] = []
    pos = 0
    n = len(sql)
    while pos < n:
        # Skip single-quoted literals cleanly
        if sql[pos] == "'":
            end = pos + 1
            while end < n:
                if sql[end] == "'":
                    if end + 1 < n and sql[end + 1] == "'":
                        end += 2
                        continue
                    end += 1
                    break
                end += 1
            out.append(sql[pos:end])
            pos = end
            continue

        match = pattern.match(sql, pos)
        if match:
            open_paren = match.end() - 1
            close_paren = _find_matching_paren(sql, open_paren)
            if close_paren != -1:
                inner = sql[open_paren + 1 : close_paren]
                rewritten_inner = _rewrite_function_calls(inner, func_name, transformer)
                args = _split_top_level_args(rewritten_inner)
                out.append(transformer(args))
                pos = close_paren + 1
                continue

        out.append(sql[pos])
        pos += 1
    return "".join(out)


def _rewrite_rlike(sql: str) -> str:
    """Rewrite `<lhs> RLIKE <rhs>` to `REGEXP_MATCHES(COALESCE(<lhs>, ''), <rhs>)`."""
    pattern = re.compile(r"\bRLIKE\b", re.IGNORECASE)
    while True:
        # Find next RLIKE outside quotes
        in_quote = False
        idx = -1
        i = 0
        n = len(sql)
        while i < n:
            if sql[i] == "'":
                if in_quote and i + 1 < n and sql[i + 1] == "'":
                    i += 2
                    continue
                in_quote = not in_quote
                i += 1
                continue
            if not in_quote and pattern.match(sql, i):
                # Ensure word boundary before RLIKE
                if i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_"):
                    idx = i
                    break
            i += 1
        if idx == -1:
            return sql

        # Scan backward for LHS expression (function call / identifier / column)
        lhs_end = idx
        while lhs_end > 0 and sql[lhs_end - 1].isspace():
            lhs_end -= 1
        lhs_start = lhs_end
        depth = 0
        while lhs_start > 0:
            ch = sql[lhs_start - 1]
            if ch == ")":
                depth += 1
            elif ch == "(":
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and ch.isspace():
                break
            lhs_start -= 1
        lhs = sql[lhs_start:lhs_end].strip()

        # Scan forward for RHS expression (string literal or function call)
        rhs_start = idx + 5  # len("RLIKE")
        while rhs_start < n and sql[rhs_start].isspace():
            rhs_start += 1
        rhs_end = rhs_start
        if rhs_end < n and sql[rhs_end] == "'":
            rhs_end += 1
            while rhs_end < n:
                if sql[rhs_end] == "'":
                    if rhs_end + 1 < n and sql[rhs_end + 1] == "'":
                        rhs_end += 2
                        continue
                    rhs_end += 1
                    break
                rhs_end += 1
        else:
            depth = 0
            while rhs_end < n:
                ch = sql[rhs_end]
                if ch == "'":
                    rhs_end += 1
                    while rhs_end < n:
                        if sql[rhs_end] == "'":
                            if rhs_end + 1 < n and sql[rhs_end + 1] == "'":
                                rhs_end += 2
                                continue
                            rhs_end += 1
                            break
                        rhs_end += 1
                    continue
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    if depth == 0:
                        break
                    depth -= 1
                elif depth == 0 and (ch.isspace() or ch in ",;"):
                    break
                rhs_end += 1
        rhs = sql[rhs_start:rhs_end].strip()

        replacement = f"REGEXP_MATCHES(COALESCE({lhs}, ''), {rhs})"
        sql = sql[:lhs_start] + replacement + sql[rhs_end:]


def _unescape_regex_literals(sql: str) -> str:
    """Convert Spark SQL double-escaped regex literals ('\\\\b', '\\\\s') to DuckDB ('\\b', '\\s')."""
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        if sql[i] == "'":
            end = i + 1
            while end < n:
                if sql[end] == "'":
                    if end + 1 < n and sql[end + 1] == "'":
                        end += 2
                        continue
                    end += 1
                    break
                end += 1
            literal = sql[i:end]
            literal = literal.replace("\\\\", "\\")
            out.append(literal)
            i = end
        else:
            out.append(sql[i])
            i += 1
    return "".join(out)


def _replace_outside_quotes(sql: str, replacer) -> str:
    """Apply a text transformation only to segments outside single-quoted literals."""
    out: list[str] = []
    i = 0
    n = len(sql)
    plain_start = 0
    while i < n:
        if sql[i] == "'":
            if i > plain_start:
                out.append(replacer(sql[plain_start:i]))
            end = i + 1
            while end < n:
                if sql[end] == "'":
                    if end + 1 < n and sql[end + 1] == "'":
                        end += 2
                        continue
                    end += 1
                    break
                end += 1
            out.append(sql[i:end])
            i = end
            plain_start = i
        else:
            i += 1
    if plain_start < n:
        out.append(replacer(sql[plain_start:]))
    return "".join(out)


def _rewrite_from_values(sql: str) -> str:
    """Wrap `FROM VALUES ... AS alias(...)` in parentheses for DuckDB."""
    pattern = re.compile(r"\bFROM\s+VALUES\b", re.IGNORECASE)
    pos = 0
    while True:
        # Find next FROM VALUES outside single quotes
        m = pattern.search(sql, pos)
        if not m:
            return sql
        # Check if inside quotes
        in_quote = False
        i = 0
        while i < m.start():
            if sql[i] == "'":
                if i + 1 < m.start() and sql[i + 1] == "'":
                    i += 2
                    continue
                in_quote = not in_quote
            i += 1
        if in_quote:
            pos = m.end()
            continue

        # Scan forward past comma-separated (...) tuples to `AS alias(...)`
        scan = m.end()
        n = len(sql)
        last_close = -1
        while scan < n:
            while scan < n and sql[scan].isspace():
                scan += 1
            if scan < n and sql[scan] == "(":
                close_idx = _find_matching_paren(sql, scan)
                if close_idx == -1:
                    break
                last_close = close_idx
                scan = close_idx + 1
                while scan < n and sql[scan].isspace():
                    scan += 1
                if scan < n and sql[scan] == ",":
                    scan += 1
                    continue
                break
            else:
                break

        if last_close != -1:
            sql = sql[: m.start()] + "FROM (VALUES" + sql[m.end() : last_close + 1] + ")" + sql[last_close + 1 :]
            pos = last_close + 3
        else:
            pos = m.end()


def translate_databricks_sql(statement: str) -> str:
    """Translate Databricks/Spark SQL syntax into DuckDB-compatible SQL."""
    sql = statement.strip()

    # Drop Delta-only table clauses
    sql = re.sub(r"\bUSING\s+DELTA\b", "", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\bCOMMENT\s+'(?:[^']|'')*'\s*;?\s*$", "", sql, flags=re.IGNORECASE)

    # Backtick identifiers -> double quotes
    sql = sql.replace("`", '"')

    # Unescape Spark-style double-backslashes in regex string literals
    sql = _unescape_regex_literals(sql)

    # Non-quoted structural rewrites
    def _non_quoted(chunk: str) -> str:
        chunk = re.sub(r"\bCURRENT_DATE\s*\(\s*\)", "CURRENT_DATE", chunk, flags=re.IGNORECASE)
        chunk = re.sub(r"\bCURRENT_TIMESTAMP\s*\(\s*\)", "CURRENT_TIMESTAMP", chunk, flags=re.IGNORECASE)
        return chunk

    sql = _replace_outside_quotes(sql, _non_quoted)
    sql = _rewrite_from_values(sql)

    # Fix `COALESCE(p.date_posted, '1970-01-01')` strict date typing in DuckDB
    sql = re.sub(
        r"COALESCE\(([^,]+?date_posted),\s*'1970-01-01'\)",
        r"COALESCE(\1, DATE '1970-01-01')",
        sql,
        flags=re.IGNORECASE,
    )

    # EXPLODE(SEQUENCE(start, end, step)) -> CAST(UNNEST(GENERATE_SERIES(CAST(start AS DATE), CAST(end AS DATE), step)) AS DATE)
    sql = _rewrite_function_calls(
        sql,
        "EXPLODE",
        lambda args: _rewrite_function_calls(
            args[0],
            "SEQUENCE",
            lambda seq_args: (
                f"CAST(UNNEST(GENERATE_SERIES(CAST({seq_args[0]} AS DATE), "
                f"CAST({seq_args[1]} AS DATE), {seq_args[2]})) AS DATE)"
            ),
        )
        if args
        else "EXPLODE()",
    )

    # dim_date `day AS "date"` ensure DATE cast
    sql = re.sub(r'\bday\s+AS\s+"date"', 'CAST(day AS DATE) AS "date"', sql)

    # CONCAT_WS(', ', COLLECT_SET(expr)) -> STRING_AGG(DISTINCT expr, ', ')
    sql = re.sub(
        r"CONCAT_WS\(\s*',\s*'\s*,\s*COLLECT_SET\(([^)]+)\)\s*\)",
        r"STRING_AGG(DISTINCT \1, ', ')",
        sql,
        flags=re.IGNORECASE,
    )

    # DATEDIFF(end, start) -> DATEDIFF('day', start, end)
    sql = _rewrite_function_calls(
        sql,
        "DATEDIFF",
        lambda args: f"DATEDIFF('day', {args[1]}, {args[0]})" if len(args) == 2 else f"DATEDIFF({', '.join(args)})",
    )

    # REGEXP_REPLACE(s, p, r) -> REGEXP_REPLACE(s, p, r, 'g')
    sql = _rewrite_function_calls(
        sql,
        "REGEXP_REPLACE",
        lambda args: f"REGEXP_REPLACE({args[0]}, {args[1]}, {args[2]}, 'g')"
        if len(args) == 3
        else f"REGEXP_REPLACE({', '.join(args)})",
    )

    # <lhs> RLIKE <rhs> -> REGEXP_MATCHES(COALESCE(<lhs>, ''), <rhs>)
    sql = _rewrite_rlike(sql)

    return sql.strip()


def _bind_named_params(sql: str, parameters: dict | list | None) -> tuple[str, dict | list | None]:
    """Convert :name named placeholders outside single-quoted literals to $name for DuckDB."""
    if not parameters or not isinstance(parameters, dict):
        return sql, parameters

    converted = _replace_outside_quotes(
        sql,
        lambda chunk: re.sub(r"(?<![:\w]):([A-Za-z_][A-Za-z0-9_]*)", r"$\1", chunk),
    )
    # DuckDB raises if extra keys are in parameters dict that aren't referenced in SQL
    used_keys = set(re.findall(r"\$([A-Za-z_][A-Za-z0-9_]*)", converted))
    filtered_params = {k: v for k, v in parameters.items() if k in used_keys}
    return converted, filtered_params


def _connection():
    import duckdb

    db_path = get_duckdb_path()
    existed = db_path.exists()
    conn = duckdb.connect(str(db_path))
    key = str(db_path)
    if not existed or key not in _MACROS_READY:
        _ensure_macros(conn)
        _MACROS_READY.add(key)
    return conn


def run_sql(statement: str, parameters: dict | list | None = None) -> int:
    """Execute one translated SQL statement against DuckDB and return affected rows."""
    translated = translate_databricks_sql(statement)
    if not translated:
        return 0
    bound_sql, bound_params = _bind_named_params(translated, parameters)
    with _DB_LOCK:
        conn = _connection()
        try:
            cursor = (
                conn.execute(bound_sql, bound_params)
                if bound_params is not None
                else conn.execute(bound_sql)
            )
            rowcount = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0
            return rowcount
        finally:
            conn.close()


def run_sql_script(script: str, parameters: dict | list | None = None) -> int:
    """Execute a multi-statement SQL script sequentially against DuckDB."""
    total = 0
    for statement in split_statements(script):
        total += run_sql(statement, parameters)
    return total


def query_rows(statement: str, parameters: dict | list | None = None) -> list[dict[str, Any]]:
    """Execute a query against DuckDB and return all rows as dicts keyed by column name."""
    translated = translate_databricks_sql(statement)
    bound_sql, bound_params = _bind_named_params(translated, parameters)
    with _DB_LOCK:
        conn = _connection()
        try:
            cursor = (
                conn.execute(bound_sql, bound_params)
                if bound_params is not None
                else conn.execute(bound_sql)
            )
            if cursor.description is None:
                return []
            columns = [desc[0] for desc in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
            return rows
        finally:
            conn.close()


def insert_rows(table: str, rows: list[dict[str, Any]]) -> int:
    """Batch-insert rows into a DuckDB table."""
    if not rows:
        logger.info("No rows to insert into %s", table)
        return 0
    columns = list(rows[0].keys())
    column_sql = ", ".join(columns)
    placeholders = ", ".join("?" for _ in columns)
    sql = f"INSERT INTO {table} ({column_sql}) VALUES ({placeholders})"
    values = [[row[col] for col in columns] for row in rows]
    with _DB_LOCK:
        conn = _connection()
        try:
            conn.executemany(sql, values)
            logger.info("Inserted %d rows into %s (duckdb)", len(values), table)
            return len(values)
        finally:
            conn.close()
