"""
Quick read-only explorer for data/ecommerce.db.
Run this after creating the database to verify its schema, row counts,
and sample business insights.
"""

import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "ecommerce.db"


def explore() -> None:
    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"Database not found at {DB_PATH}. Run `python scripts/create_db.py` first."
        )

    # Open in SQLite URI read-only mode (the same safety pattern our agent will use!)
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)
    try:
        cur = conn.cursor()

        print("=== TABLES & ROW COUNTS ===")
        tables = cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()

        for (table_name,) in tables:
            count = cur.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
            cols = cur.execute(f"PRAGMA table_info({table_name})").fetchall()
            col_list = ", ".join(f"{c[1]} ({c[2]})" for c in cols)
            print(f"\n- {table_name} ({count} rows)")
            print(f"  Columns: {col_list}")

        print("\n=== SAMPLE CHECK: 2025 QUARTERLY COMPLETED REVENUE BY CATEGORY ===")
        rows = cur.execute(
            """
            SELECT
                p.category,
                'Q' || ((CAST(strftime('%m', o.order_date) AS INTEGER) - 1) / 3 + 1) AS quarter,
                ROUND(SUM(oi.quantity * oi.unit_price * (1 - o.discount_pct)), 2) AS net_revenue
            FROM orders o
            JOIN order_items oi ON o.order_id = oi.order_id
            JOIN products p ON oi.product_id = p.product_id
            WHERE o.status = 'completed'
              AND strftime('%Y', o.order_date) = '2025'
            GROUP BY p.category, quarter
            ORDER BY p.category, quarter
            """
        ).fetchall()

        for category, quarter, revenue in rows:
            print(f"  {category:<20} {quarter}: ${revenue:>10,.2f}")

        print("\n=== SAMPLE CHECK: RETURN RATE BY CATEGORY ===")
        ret_rows = cur.execute(
            """
            SELECT
                p.category,
                COUNT(DISTINCT o.order_id) AS total_orders,
                COUNT(DISTINCT CASE WHEN o.status = 'returned' THEN o.order_id END) AS returned_orders,
                ROUND(
                    100.0 * COUNT(DISTINCT CASE WHEN o.status = 'returned' THEN o.order_id END)
                    / COUNT(DISTINCT o.order_id),
                    1
                ) AS return_rate_pct
            FROM orders o
            JOIN order_items oi ON o.order_id = oi.order_id
            JOIN products p ON oi.product_id = p.product_id
            GROUP BY p.category
            ORDER BY return_rate_pct DESC
            """
        ).fetchall()

        for category, total, returned, pct in ret_rows:
            print(f"  {category:<20} {returned:>3}/{total:<4} ({pct}%)")
    finally:
        conn.close()


if __name__ == "__main__":
    explore()
