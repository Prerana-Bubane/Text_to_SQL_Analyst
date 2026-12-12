"""
Database helpers for dynamic schema inspection and read-only SQLite execution
with query timeout protection (SQLite progress handler) and row capping.
"""

import sqlite3
import time
from pathlib import Path
from typing import Any

from src.config import DB_PATH

DEFAULT_TIMEOUT_SECONDS = 3.0
DEFAULT_MAX_FETCH_ROWS = 200


class QueryTimeoutError(sqlite3.OperationalError):
    """Raised when a SQLite query exceeds the configured execution timeout."""


def _connect_readonly(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Open SQLite in URI read-only mode so write statements fail at the DB layer."""
    if not db_path.exists():
        raise FileNotFoundError(
            f"Database not found at {db_path}. Run `python scripts/create_db.py` first."
        )
    return sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)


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
            for _, col_name, col_type, not_null, _, is_pk in cols:
                flags = []
                if is_pk:
                    flags.append("PK")
                if not_null:
                    flags.append("NOT NULL")
                flag_str = f" [{', '.join(flags)}]" if flags else ""

                # Dynamic profiling (zero hardcoding):
                # 1) Date range for *_date columns
                # 2) Distinct values for low-cardinality categorical TEXT columns
                extra_hint = ""
                col_upper = (col_type or "").upper()
                if "TEXT" in col_upper and "date" in col_name.lower():
                    min_val, max_val = cur.execute(
                        f'SELECT MIN("{col_name}"), MAX("{col_name}") FROM "{table_name}"'
                    ).fetchone()
                    if min_val is not None and max_val is not None:
                        extra_hint = f" | range: {min_val} to {max_val}"
                elif "TEXT" in col_upper and not any(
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
                    section.append(f"  {row}")

            sections.append("\n".join(section))

        return "\n\n".join(sections)
    finally:
        conn.close()


def execute_sql_query(
    sql: str,
    db_path: Path = DB_PATH,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_rows: int = DEFAULT_MAX_FETCH_ROWS,
) -> tuple[list[str], list[list[Any]]]:
    """
    Execute a SQL query against SQLite in read-only mode with:
    1. URI `mode=ro` read-only enforcement at the SQLite layer
    2. A real query execution timeout via `set_progress_handler`
    3. A secondary fetch cap (`fetchmany(max_rows)`)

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
        conn.set_progress_handler(None, 0)
        conn.close()
