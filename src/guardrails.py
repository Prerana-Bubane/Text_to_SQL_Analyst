"""
Code-based (deterministic, non-LLM) SQL guardrails.

Security philosophy: Never trust an LLM to enforce its own safety rules.
Every generated query must pass deterministic Python validation before touching SQLite:
1. Reject LLM refusal / unsafe-request markers (e.g., prompt-injection refusals).
2. Strip SQL comments so payloads cannot be smuggled inside /* ... */ or -- ...
3. Allow ONLY a single SQL statement (blocks stacked queries like `SELECT 1; DROP TABLE orders;`).
4. Allow ONLY read-only SELECT queries (including `WITH ... SELECT ...` CTEs).
5. Explicitly block forbidden write/DDL/admin keywords (INSERT, UPDATE, DELETE, DROP,
   ALTER, CREATE, REPLACE, TRUNCATE, ATTACH, DETACH, PRAGMA, VACUUM, REINDEX, EXPLAIN, etc.)
   and internal sqlite_master / sqlite_schema tables outside string literals.
6. Enforce a maximum row LIMIT (appending or capping LIMIT automatically).
"""

import re
from dataclasses import dataclass, field

import sqlparse
from sqlparse import tokens as T

DEFAULT_MAX_ROWS = 200

FORBIDDEN_KEYWORDS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "CREATE",
    "REPLACE",
    "TRUNCATE",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "VACUUM",
    "REINDEX",
    "EXPLAIN",
    "LOAD_EXTENSION",
    "GRANT",
    "REVOKE",
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT",
    "RELEASE",
    "RANDOMBLOB",
    "ZEROBLOB",
}

FORBIDDEN_SYSTEM_TABLES = {
    "SQLITE_MASTER",
    "SQLITE_SCHEMA",
    "SQLITE_TEMP_MASTER",
    "SQLITE_TEMP_SCHEMA",
}

FORBIDDEN_PII_COLUMNS = {
    "EMAIL",
    "EMAIL_ADDRESS",
    "PHONE",
    "PHONE_NUMBER",
    "SSN",
    "SOCIAL_SECURITY_NUMBER",
    "PASSWORD",
    "PASSWORD_HASH",
    "CREDIT_CARD",
    "API_KEY",
    "SECRET",
}


@dataclass
class GuardrailResult:
    passed: bool
    safe_sql: str = ""
    reason: str = ""
    notes: list[str] = field(default_factory=list)


def _iter_non_literal_tokens(parsed_statement):
    """Yield flattened leaf tokens excluding whitespace, comments, and string literals."""
    for token in parsed_statement.flatten():
        if token.is_whitespace:
            continue
        if token.ttype in T.Comment:
            continue
        if token.ttype in T.Literal.String:
            continue
        yield token


def _enforce_row_limit(sql: str, max_rows: int) -> tuple[str, list[str]]:
    """
    Ensure the outer SELECT query has a LIMIT <= max_rows.
    Handles:
      - No trailing LIMIT -> appends `LIMIT <max_rows>`
      - `LIMIT <n>` or `LIMIT <n> OFFSET <m>` -> caps <n> at max_rows
      - `LIMIT <offset>, <count>` (SQLite comma form) -> caps <count> at max_rows
    """
    notes: list[str] = []
    cleaned = sql.rstrip().rstrip(";").rstrip()

    # Check SQLite comma syntax: LIMIT offset, count
    comma_match = re.search(
        r"(\bLIMIT\s+\d+\s*,\s*)(\d+)\s*$",
        cleaned,
        flags=re.IGNORECASE,
    )
    if comma_match:
        current_limit = int(comma_match.group(2))
        if current_limit > max_rows:
            cleaned = (
                cleaned[: comma_match.start(2)]
                + str(max_rows)
                + cleaned[comma_match.end(2) :]
            )
            notes.append(f"Capped LIMIT from {current_limit} to {max_rows}.")
        return cleaned, notes

    # Check standard syntax: LIMIT count [OFFSET offset]
    limit_match = re.search(
        r"\bLIMIT\s+(\d+)(\s+OFFSET\s+\d+)?\s*$",
        cleaned,
        flags=re.IGNORECASE,
    )
    if limit_match:
        current_limit = int(limit_match.group(1))
        if current_limit > max_rows:
            cleaned = (
                cleaned[: limit_match.start(1)]
                + str(max_rows)
                + cleaned[limit_match.end(1) :]
            )
            notes.append(f"Capped LIMIT from {current_limit} to {max_rows}.")
        return cleaned, notes

    # No outer LIMIT found -> append one
    cleaned = f"{cleaned}\nLIMIT {max_rows}"
    notes.append(f"Automatically added LIMIT {max_rows}.")
    return cleaned, notes


def validate_sql(raw_sql: str, max_rows: int = DEFAULT_MAX_ROWS) -> GuardrailResult:
    """Validate and normalize a generated SQL query using deterministic rules."""
    if not raw_sql or not raw_sql.strip():
        return GuardrailResult(
            passed=False,
            reason="Empty SQL query.",
        )

    stripped = raw_sql.strip()

    # 1. Catch explicit prompt-injection / unsafe-request refusal marker from SQL generator
    if stripped.upper().startswith("UNSAFE_REQUEST:"):
        detail = stripped.split(":", 1)[1].strip() or "Unsafe or non-read-only request detected."
        return GuardrailResult(
            passed=False,
            reason=f"Blocked unsafe request: {detail}",
        )

    # 2. Strip comments so hidden keywords/semicolons cannot bypass checks
    no_comments = sqlparse.format(stripped, strip_comments=True).strip()
    if not no_comments:
        return GuardrailResult(
            passed=False,
            reason="Query contained only comments and no executable SQL.",
        )

    # 3. Split statements and enforce single-statement execution only
    statements = [s.strip() for s in sqlparse.split(no_comments) if s.strip()]
    if len(statements) == 0:
        return GuardrailResult(passed=False, reason="No valid SQL statement found.")
    if len(statements) > 1:
        return GuardrailResult(
            passed=False,
            reason=f"Multiple SQL statements detected ({len(statements)}). Only a single SELECT statement is allowed.",
        )

    single_sql = statements[0]
    parsed_list = sqlparse.parse(single_sql)
    if not parsed_list:
        return GuardrailResult(passed=False, reason="Could not parse SQL statement.")
    parsed = parsed_list[0]

    # 4. Inspect flattened non-literal tokens
    tokens = list(_iter_non_literal_tokens(parsed))
    if not tokens:
        return GuardrailResult(passed=False, reason="No SQL tokens found after parsing.")

    # First meaningful token MUST be SELECT or WITH (for CTEs)
    first_upper = tokens[0].value.strip().upper()
    if first_upper not in {"SELECT", "WITH"}:
        return GuardrailResult(
            passed=False,
            reason=f"Only read-only SELECT queries are allowed (found '{first_upper}').",
        )

    # Extra check: any unquoted semicolon inside tokens (defends against parser quirks)
    for tok in tokens:
        val_upper = tok.value.strip().upper()
        # Allow a single trailing semicolon only at the very end
        if val_upper == ";" and tok is not tokens[-1]:
            return GuardrailResult(
                passed=False,
                reason="Embedded semicolon detected. Only a single SELECT statement is allowed.",
            )

        # Strip surrounding quotes/brackets on identifiers before checking forbidden names
        clean_word = val_upper.strip('"`[]')
        if clean_word in FORBIDDEN_KEYWORDS:
            return GuardrailResult(
                passed=False,
                reason=f"Forbidden SQL keyword detected: '{clean_word}'. Only read-only SELECT queries are permitted.",
            )
        if clean_word.startswith("PRAGMA_"):
            return GuardrailResult(
                passed=False,
                reason=f"SQLite PRAGMA table-valued function '{clean_word}' is not permitted.",
            )
        if clean_word in FORBIDDEN_SYSTEM_TABLES or clean_word.startswith("SQLITE_"):
            return GuardrailResult(
                passed=False,
                reason=f"Direct access to internal SQLite object '{clean_word}' is not permitted.",
            )
        if clean_word in FORBIDDEN_PII_COLUMNS:
            return GuardrailResult(
                passed=False,
                reason=f"Access to restricted PII column '{clean_word.lower()}' is not permitted.",
            )

    # If the query starts with WITH (CTE), confirm it actually contains a SELECT
    if first_upper == "WITH":
        has_select = any(t.value.strip().upper() == "SELECT" for t in tokens)
        if not has_select:
            return GuardrailResult(
                passed=False,
                reason="WITH clause must end in a read-only SELECT statement.",
            )

    # Confirm sqlparse classifies the statement as SELECT (or UNKNOWN for CTEs that we already verified)
    stmt_type = parsed.get_type()
    if stmt_type not in {"SELECT", "UNKNOWN"}:
        return GuardrailResult(
            passed=False,
            reason=f"Blocked non-SELECT statement type: '{stmt_type}'.",
        )

    # 5. Enforce row LIMIT
    safe_sql, notes = _enforce_row_limit(single_sql, max_rows=max_rows)

    return GuardrailResult(
        passed=True,
        safe_sql=safe_sql,
        reason="Passed all read-only SQL safety checks.",
        notes=notes,
    )
