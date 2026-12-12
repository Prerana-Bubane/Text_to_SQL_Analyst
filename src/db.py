"""
Database helpers for dynamic schema inspection and read-only SQLite execution
with query timeout protection (SQLite progress handler) and row capping.
"""

import sqlite3
import time
from pathlib import Path
from typing import Any

from src.config import DB_PATH
from src.guardrails import FORBIDDEN_PII_COLUMNS

DEFAULT_TIMEOUT_SECONDS = 3.0
DEFAULT_MAX_FETCH_ROWS = 200

# SQLite C-engine resource limits (prevent instant memory/CPU DoS before timeout can fire)
MAX_SQLITE_LENGTH_BYTES = 1_000_000       # 1 MB max string/BLOB (blocks randomblob/zeroblob/printf bombs)
MAX_SQLITE_SQL_LENGTH_BYTES = 100_000     # 100 KB max SQL statement size
MAX_SQLITE_EXPR_DEPTH = 100               # Cap expression tree nesting depth
MAX_SQLITE_COMPOUND_SELECT = 20           # Cap chained UNION/INTERSECT/EXCEPT queries
MAX_SQLITE_LIKE_PATTERN_LENGTH = 500      # Cap LIKE pattern length against backtracking


class QueryTimeoutError(sqlite3.OperationalError):
    """Raised when a SQLite query exceeds the configured execution timeout."""


def _connect_readonly(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """
    Open SQLite in URI read-only mode and apply strict C-level resource limits
    so write attempts and memory-allocation bombs fail inside SQLite itself.
    """
    if not db_path.exists():
        raise FileNotFoundError(
            f"Database not found at {db_path}. Run `python scripts/create_db.py` first."
        )
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)

    # Cap string/blob allocations and parser limits at the SQLite engine layer (Python 3.11+)
    if hasattr(conn, "setlimit"):
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_SQLITE_LENGTH_BYTES)
        conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQLITE_SQL_LENGTH_BYTES)
        conn.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, MAX_SQLITE_EXPR_DEPTH)
        conn.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, MAX_SQLITE_COMPOUND_SELECT)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, MAX_SQLITE_LIKE_PATTERN_LENGTH)

    return conn


def get_schema_summary(db_path: Path = DB_PATH, sample_rows: int = 2) -> str:
    """
    Inspect the database dynamically (zero hardcoded tables or columns).
    Returns a clean, LLM-friendly schema description including:
    - Table names and row counts
    - Column names, types, and primary keys
    - Foreign key relationships
    - A couple of sample rows per table so the model sees real formatting/values
    """
    conn = _connect_readonly(db_path)
    try:
        cur = conn.cursor()
        tables = cur.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()

        sections: list[str] = []
        for (table_name,) in tables:
            row_count = cur.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
            cols = cur.execute(f'PRAGMA table_info("{table_name}")').fetchall()
            fks = cur.execute(f'PRAGMA foreign_key_list("{table_name}")').fetchall()

            col_lines = []
            pii_col_indices: set[int] = set()
            for col_idx, (_, col_name, col_type, not_null, _, is_pk) in enumerate(cols):
                is_pii = col_name.upper() in FORBIDDEN_PII_COLUMNS
                if is_pii:
                    pii_col_indices.add(col_idx)
                flags = []
                if is_pk:
                    flags.append("PK")
                if not_null:
                    flags.append("NOT NULL")
                if is_pii:
                    flags.append("PII - RESTRICTED")
                flag_str = f" [{', '.join(flags)}]" if flags else ""

                # Dynamic profiling (zero hardcoding):
                # 1) Date range for *_date columns
                # 2) Distinct values for low-cardinality categorical TEXT columns
                extra_hint = ""
                col_upper = (col_type or "").upper()
                if not is_pii and "TEXT" in col_upper and "date" in col_name.lower():
                    min_val, max_val = cur.execute(
                        f'SELECT MIN("{col_name}"), MAX("{col_name}") FROM "{table_name}"'
                    ).fetchone()
                    if min_val is not None and max_val is not None:
                        extra_hint = f" | range: {min_val} to {max_val}"
                elif not is_pii and "TEXT" in col_upper and not any(
                    skip in col_name.lower() for skip in ("email", "name", "id")
                ):
                    distinct_rows = cur.execute(
                        f'SELECT DISTINCT "{col_name}" FROM "{table_name}" '
                        f'WHERE "{col_name}" IS NOT NULL ORDER BY "{col_name}" LIMIT 13'
                    ).fetchall()
                    if 1 <= len(distinct_rows) <= 12:
                        vals = [r[0] for r in distinct_rows]
                        extra_hint = f" | distinct values: {vals}"

                col_lines.append(f"  - {col_name} ({col_type}){flag_str}{extra_hint}")

            fk_lines = [
                f"  - {fk[3]} -> {fk[2]}.{fk[4]}"
                for fk in fks
            ]

            samples = cur.execute(
                f'SELECT * FROM "{table_name}" LIMIT ?', (sample_rows,)
            ).fetchall()
            col_names = [c[1] for c in cols]

            section = [f"Table: {table_name} ({row_count} rows)", "Columns:"]
            section.extend(col_lines)
            if fk_lines:
                section.append("Foreign Keys:")
                section.extend(fk_lines)
            if samples:
                section.append(f"Sample rows ({', '.join(col_names)}):")
                for row in samples:
                    redacted_row = tuple(
                        "[REDACTED_PII]" if idx in pii_col_indices else val
                        for idx, val in enumerate(row)
                    )
                    section.append(f"  {redacted_row}")

            sections.append("\n".join(section))

        return "\n\n".join(sections)
    finally:
        conn.close()


BLOCKED_AUTHORIZER_FUNCTIONS = {
    "load_extension",
    "sqlite_version",
    "sqlite_source_id",
    "sqlite_compileoption_used",
    "sqlite_compileoption_get",
}


def _readonly_select_authorizer(
    action: int,
    arg1: str | None,
    arg2: str | None,
    dbname: str | None,
    source: str | None,
) -> int:
    """
    SQLite C-engine authorizer for defense-in-depth during query execution:
    - Allows SELECT, RECURSIVE CTEs, safe SQL functions, and READs on user tables.
    - Denies PRAGMA (including pragma_* table-valued functions), ATTACH/DETACH,
      all DDL/DML writes, sqlite_* system tables/functions, and load_extension.
    """
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == getattr(sqlite3, "SQLITE_RECURSIVE", 33):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        table_name = (arg1 or "").lower()
        col_name = (arg2 or "").upper()
        if table_name.startswith("sqlite_") or table_name.startswith("pragma_"):
            return sqlite3.SQLITE_DENY
        if col_name in FORBIDDEN_PII_COLUMNS:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION:
        func_name = (arg2 or "").lower()
        if func_name in BLOCKED_AUTHORIZER_FUNCTIONS or func_name.startswith("pragma_"):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def execute_sql_query(
    sql: str,
    db_path: Path = DB_PATH,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_rows: int = DEFAULT_MAX_FETCH_ROWS,
) -> tuple[list[str], list[list[Any]]]:
    """
    Execute a SQL query against SQLite in read-only mode with:
    1. URI `mode=ro` read-only enforcement + C-level `setlimit` resource caps
    2. Strict `set_authorizer` denying PRAGMA / pragma_* / sqlite_* / writes at the engine layer
    3. A real query execution timeout via `set_progress_handler`
    4. A secondary fetch cap (`fetchmany(max_rows)`)

    Returns (column_names, rows). Raises QueryTimeoutError or sqlite3.Error on failure.
    """
    conn = _connect_readonly(db_path)
    deadline = time.monotonic() + timeout_seconds
    timed_out = False

    def _progress_handler() -> int:
        nonlocal timed_out
        if time.monotonic() > deadline:
            timed_out = True
            return 1  # Non-zero interrupts the running SQLite query immediately
        return 0

    try:
        conn.set_authorizer(_readonly_select_authorizer)
        # Check the deadline every 1,000 SQLite virtual-machine instructions
        conn.set_progress_handler(_progress_handler, 1000)
        cur = conn.cursor()
        cur.execute(sql)
        columns = [desc[0] for desc in cur.description] if cur.description else []
        rows = [list(r) for r in cur.fetchmany(max_rows)]
        return columns, rows
    except sqlite3.OperationalError as exc:
        if timed_out or "interrupted" in str(exc).lower():
            raise QueryTimeoutError(
                f"Query timed out after {timeout_seconds:.1f}s and was aborted."
            ) from exc
        raise
    finally:
        conn.set_authorizer(None)
        conn.set_progress_handler(None, 0)
        conn.close()
