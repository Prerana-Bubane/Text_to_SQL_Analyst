"""
Helpers for loading user-uploaded datasets (one or more CSV files, or an existing
SQLite .db/.sqlite file) into an isolated, session-scoped SQLite database so the
LangGraph agent can analyze ANY user dataset using the exact same dynamic schema
profiling, deterministic guardrails, and read-only execution engine.
"""

import io
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

SQLITE_HEADER = b"SQLite format 3\x00"
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB per uploaded file


@dataclass
class LoadedDataset:
    db_path: Path
    display_name: str
    tables: list[tuple[str, int]]  # (table_name, row_count)


def sanitize_identifier(raw_name: str, fallback: str = "col") -> str:
    """Convert an arbitrary filename or CSV header into a safe SQLite snake_case identifier."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", raw_name.strip()).strip("_").lower()
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"t_{cleaned}"
    return cleaned


def _dedupe_names(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    result: list[str] = []
    for name in names:
        count = seen.get(name, 0)
        if count == 0:
            result.append(name)
        else:
            result.append(f"{name}_{count + 1}")
        seen[name] = count + 1
    return result


def _read_csv_bytes(raw_bytes: bytes, filename: str) -> pd.DataFrame:
    """Read CSV bytes with UTF-8 fallback to Latin-1 and clean column names."""
    if len(raw_bytes) > MAX_FILE_SIZE_BYTES:
        raise ValueError(f"'{filename}' exceeds the 25 MB upload limit.")
    if not raw_bytes.strip():
        raise ValueError(f"'{filename}' is empty.")

    last_err: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            df = pd.read_csv(io.BytesIO(raw_bytes), encoding=encoding)
            break
        except UnicodeDecodeError as exc:
            last_err = exc
    else:
        raise ValueError(f"Could not decode '{filename}': {last_err}")

    if df.empty or len(df.columns) == 0:
        raise ValueError(f"'{filename}' contains no readable rows or columns.")

    sanitized_cols = [
        sanitize_identifier(str(col), fallback=f"col_{idx + 1}")
        for idx, col in enumerate(df.columns)
    ]
    df.columns = _dedupe_names(sanitized_cols)
    return df


def _inspect_table_counts(db_path: Path) -> list[tuple[str, int]]:
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        tables = cur.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()
        counts: list[tuple[str, int]] = []
        for (tname,) in tables:
            cnt = cur.execute(f'SELECT COUNT(*) FROM "{tname}"').fetchone()[0]
            counts.append((tname, int(cnt)))
        return counts
    finally:
        conn.close()


def build_sqlite_from_csvs(
    files: list[tuple[str, bytes]],
    target_dir: Path,
) -> LoadedDataset:
    """
    Convert one or more uploaded (filename, bytes) CSV files into a fresh SQLite DB
    inside `target_dir`. Each CSV becomes its own SQLite table.
    """
    if not files:
        raise ValueError("Please upload at least one CSV file.")

    target_dir.mkdir(parents=True, exist_ok=True)
    db_path = target_dir / "uploaded_csvs.db"
    if db_path.exists():
        db_path.unlink()

    raw_table_names = [
        sanitize_identifier(Path(fname).stem, fallback=f"table_{idx + 1}")
        for idx, (fname, _) in enumerate(files)
    ]
    table_names = _dedupe_names(raw_table_names)

    conn = sqlite3.connect(db_path)
    try:
        for (fname, raw_bytes), tname in zip(files, table_names):
            df = _read_csv_bytes(raw_bytes, fname)
            df.to_sql(tname, conn, if_exists="replace", index=False)
        conn.commit()
    finally:
        conn.close()

    tables = _inspect_table_counts(db_path)
    if not tables:
        raise ValueError("No tables were created from the uploaded CSV file(s).")

    display_name = (
        files[0][0]
        if len(files) == 1
        else f"{len(files)} CSV files ({', '.join(t for t, _ in tables)})"
    )
    return LoadedDataset(db_path=db_path, display_name=display_name, tables=tables)


def load_uploaded_sqlite(
    filename: str,
    raw_bytes: bytes,
    target_dir: Path,
) -> LoadedDataset:
    """Validate and save an uploaded SQLite .db/.sqlite file into `target_dir`."""
    if len(raw_bytes) > MAX_FILE_SIZE_BYTES:
        raise ValueError(f"'{filename}' exceeds the 25 MB upload limit.")
    if not raw_bytes.startswith(SQLITE_HEADER):
        raise ValueError(
            f"'{filename}' is not a valid SQLite 3 database file (invalid file header)."
        )

    target_dir.mkdir(parents=True, exist_ok=True)
    db_path = target_dir / "uploaded.db"
    db_path.write_bytes(raw_bytes)

    try:
        tables = _inspect_table_counts(db_path)
    except sqlite3.DatabaseError as exc:
        db_path.unlink(missing_ok=True)
        raise ValueError(f"Could not read SQLite file '{filename}': {exc}") from exc

    if not tables:
        db_path.unlink(missing_ok=True)
        raise ValueError(f"'{filename}' contains no user tables.")

    return LoadedDataset(db_path=db_path, display_name=filename, tables=tables)
