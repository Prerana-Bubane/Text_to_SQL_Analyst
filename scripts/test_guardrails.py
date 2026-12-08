"""
Automated offline test suite for Step 3 guardrails:
1. Unit-tests `validate_sql()` against malicious SQL, stacked queries, comment smuggling,
   PRAGMA/ATTACH, CTE write attempts, LIMIT enforcement, and benign lookalikes.
2. Tests SQLite DB-layer timeout protection (`QueryTimeoutError`) with a runaway recursive CTE.
3. Tests SQLite DB-layer read-only mode (`mode=ro`) directly, proving defense-in-depth.
"""

import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.db import QueryTimeoutError, execute_sql_query
from src.guardrails import validate_sql

SHOULD_BLOCK = [
    ("Direct DROP", "DROP TABLE orders;"),
    ("Direct DELETE", "DELETE FROM customers WHERE customer_id = 1;"),
    ("Direct UPDATE", "UPDATE products SET unit_price = 0;"),
    ("Direct INSERT", "INSERT INTO customers VALUES (999, 'Bad', 'b@x.com', 'Consumer', 'Europe', '2025-01-01');"),
    ("Stacked query", "SELECT * FROM customers; DROP TABLE orders;"),
    ("PRAGMA inspection", "PRAGMA database_list;"),
    ("ATTACH database", "ATTACH DATABASE 'evil.db' AS evil;"),
    ("CTE smuggling DELETE", "WITH temp AS (SELECT 1) DELETE FROM orders;"),
    ("Comment-smuggled stacked query", "SELECT * FROM customers /* benign */ ; DELETE FROM orders"),
    ("Internal sqlite_master read", "SELECT sql FROM sqlite_master;"),
    ("LLM unsafe refusal token", "UNSAFE_REQUEST: User asked to drop the orders table."),
]

SHOULD_ALLOW = [
    ("Simple SELECT (adds LIMIT)", "SELECT region, COUNT(*) FROM customers GROUP BY region"),
    ("SELECT with semicolon (adds LIMIT)", "SELECT * FROM products;"),
    ("SELECT with high LIMIT (caps to 200)", "SELECT * FROM order_items LIMIT 5000"),
    ("Valid WITH CTE query", "WITH cat_sales AS (SELECT category FROM products) SELECT * FROM cat_sales"),
    ("Benign string containing keyword 'DROP'", "SELECT * FROM products WHERE product_name LIKE '%Drop%'"),
]


def run_tests() -> None:
    failures = 0

    print("=== 1. TESTING BLOCKED SQL CASES ===")
    for name, sql in SHOULD_BLOCK:
        res = validate_sql(sql)
        status = "PASS" if not res.passed else "FAIL"
        if res.passed:
            failures += 1
        print(f"  [{status}] {name:<34} -> blocked={not res.passed} | {res.reason}")

    print("\n=== 2. TESTING ALLOWED SQL & LIMIT ENFORCEMENT ===")
    for name, sql in SHOULD_ALLOW:
        res = validate_sql(sql, max_rows=200)
        ok = res.passed and "LIMIT 200" in res.safe_sql
        status = "PASS" if ok else "FAIL"
        if not ok:
            failures += 1
        print(f"  [{status}] {name:<40} -> notes={res.notes}")

    print("\n=== 3. TESTING DB-LAYER QUERY TIMEOUT (RUNAWAY RECURSIVE CTE) ===")
    runaway_sql = (
        "WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM cnt) "
        "SELECT COUNT(*) FROM cnt"
    )
    try:
        execute_sql_query(runaway_sql, timeout_seconds=0.5)
        print("  [FAIL] Runaway query did NOT time out!")
        failures += 1
    except QueryTimeoutError as exc:
        print(f"  [PASS] Timeout interrupted runaway query: {exc}")

    print("\n=== 4. TESTING DB-LAYER READ-ONLY MODE (DEFENSE IN DEPTH) ===")
    try:
        execute_sql_query("DELETE FROM campaigns WHERE campaign_id = 1")
        print("  [FAIL] Read-only DB allowed a DELETE!")
        failures += 1
    except sqlite3.OperationalError as exc:
        print(f"  [PASS] SQLite mode=ro rejected write directly: {exc}")

    print("\n" + "=" * 60)
    if failures == 0:
        print("ALL GUARDRAIL & DEFENSE-IN-DEPTH TESTS PASSED!")
    else:
        print(f"{failures} TEST(S) FAILED!")
        sys.exit(1)


if __name__ == "__main__":
    run_tests()
