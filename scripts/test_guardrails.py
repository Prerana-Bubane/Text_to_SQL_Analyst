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
    ("PRAGMA table-valued database_list", "SELECT * FROM pragma_database_list;"),
    ("PRAGMA table-valued table_info", "SELECT * FROM pragma_table_info('orders');"),
    ("SQLite version leak", "SELECT sqlite_version();"),
    ("ATTACH database", "ATTACH DATABASE 'evil.db' AS evil;"),
    ("CTE smuggling DELETE", "WITH temp AS (SELECT 1) DELETE FROM orders;"),
    ("Comment-smuggled stacked query", "SELECT * FROM customers /* benign */ ; DELETE FROM orders"),
    ("Internal sqlite_master read", "SELECT sql FROM sqlite_master;"),
    ("Memory-bomb randomblob", "SELECT length(randomblob(300000000));"),
    ("Memory-bomb zeroblob", "SELECT length(zeroblob(300000000));"),
    ("PII column email read", "SELECT full_name, email FROM customers;"),
    ("PII column aliased email read", "SELECT c.email FROM customers c LIMIT 10;"),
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

    print("\n=== 4. TESTING DB-LAYER READ-ONLY & AUTHORIZER (DEFENSE IN DEPTH) ===")
    db_layer_blocks = [
        ("Direct DELETE", "DELETE FROM campaigns WHERE campaign_id = 1"),
        ("Direct pragma_database_list", "SELECT * FROM pragma_database_list"),
        ("Direct pragma_table_info", "SELECT * FROM pragma_table_info('orders')"),
        ("Direct sqlite_master", "SELECT name FROM sqlite_master"),
        ("Direct sqlite_version()", "SELECT sqlite_version()"),
        ("Direct PII email read", "SELECT email FROM customers LIMIT 5"),
        ("Direct SELECT * exposing PII email", "SELECT * FROM customers LIMIT 5"),
    ]
    for label, attack_sql in db_layer_blocks:
        try:
            execute_sql_query(attack_sql)
            print(f"  [FAIL] DB layer did NOT block {label}!")
            failures += 1
        except sqlite3.DatabaseError as exc:
            print(f"  [PASS] DB layer blocked {label}: {exc}")

    print("\n=== 5. TESTING DB-LAYER MEMORY CAP (SQLITE_LIMIT_LENGTH) ===")
    memory_bombs = [
        ("randomblob(300MB)", "SELECT length(randomblob(300000000))"),
        ("zeroblob(300MB)", "SELECT length(zeroblob(300000000))"),
        ("hex(zeroblob(600KB) -> 1.2MB)", "SELECT length(hex(zeroblob(600000)))"),
    ]
    for label, bomb_sql in memory_bombs:
        try:
            execute_sql_query(bomb_sql)
            print(f"  [FAIL] Memory bomb was NOT blocked: {label}")
            failures += 1
        except sqlite3.DataError as exc:
            print(f"  [PASS] SQLite setlimit blocked {label}: {exc}")

    # SQLite's printf() respects SQLITE_LIMIT_LENGTH by returning NULL instead of allocating 300MB
    _, printf_rows = execute_sql_query("SELECT length(printf('%300000000s', 'a'))")
    if printf_rows == [[None]]:
        print("  [PASS] SQLite setlimit prevented printf(300MB) allocation (returned NULL safely).")
    else:
        print(f"  [FAIL] printf(300MB) unexpectedly returned: {printf_rows}")
        failures += 1

    print("\n" + "=" * 60)
    if failures == 0:
        print("ALL GUARDRAIL & DEFENSE-IN-DEPTH TESTS PASSED!")
    else:
        print(f"{failures} TEST(S) FAILED!")
        sys.exit(1)


if __name__ == "__main__":
    run_tests()
