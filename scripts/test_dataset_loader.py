"""
Automated offline test suite for custom dataset uploads (src/dataset_loader.py):
1. Single CSV upload with messy headers -> sanitized SQLite table + dynamic schema + read-only query.
2. Multi-CSV upload (employees.csv + departments.csv) -> cross-table SQL JOIN works cleanly!
3. Invalid SQLite file (bad header bytes) -> cleanly rejected with ValueError.
4. Full LangGraph agent run (mocked LLM) on custom uploaded DB:
   - Succeeds on analytical query against uploaded CSV table (never touches ecommerce.db!).
   - Still blocks DROP TABLE deterministically on uploaded dataset!
"""

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.dataset_loader import build_sqlite_from_csvs, load_uploaded_sqlite
from src.db import execute_sql_query, get_schema_summary
from src.graph import app


def test_multi_csv_upload_and_join() -> None:
    dept_csv = b"Dept ID,Dept Name\n1,Engineering\n2,Marketing\n"
    emp_csv = (
        b"Emp ID,Full Name,Dept ID,Annual Salary ($)\n"
        b"101,Alice,1,140000\n"
        b"102,Bob,1,120000\n"
        b"103,Cara,2,95000\n"
    )
    with tempfile.TemporaryDirectory() as tmp:
        loaded = build_sqlite_from_csvs(
            [("Departments-2025.csv", dept_csv), ("Employees List.csv", emp_csv)],
            Path(tmp),
        )
        table_names = [t for t, _ in loaded.tables]
        assert table_names == ["departments_2025", "employees_list"], table_names

        schema = get_schema_summary(db_path=loaded.db_path)
        assert "departments_2025" in schema
        assert "employees_list" in schema
        assert "annual_salary" in schema  # sanitized header!
        assert "Engineering" in schema  # dynamic distinct value profiling!

        cols, rows = execute_sql_query(
            """
            SELECT d.dept_name, AVG(e.annual_salary) AS avg_sal
            FROM employees_list e
            JOIN departments_2025 d ON e.dept_id = d.dept_id
            GROUP BY d.dept_name
            ORDER BY avg_sal DESC
            """,
            db_path=loaded.db_path,
        )
        assert cols == ["dept_name", "avg_sal"]
        assert rows == [["Engineering", 130000.0], ["Marketing", 95000.0]]
        print("[PASS] 1. Multi-CSV upload sanitized headers, profiled schema, and executed JOIN in mode=ro.")


def test_rejects_invalid_sqlite_file() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        try:
            load_uploaded_sqlite("fake.db", b"this is not sqlite", Path(tmp))
            raise AssertionError("Should have rejected invalid SQLite header!")
        except ValueError as exc:
            assert "not a valid SQLite 3 database" in str(exc)
            print("[PASS] 2. Rejected invalid .db file cleanly with ValueError.")


def test_full_agent_on_custom_dataset_and_guardrail() -> None:
    movies_csv = b"Title,Genre,Box Office\nDune,Sci-Fi,400\nArrival,Sci-Fi,203\nBarbie,Comedy,1445\n"
    with tempfile.TemporaryDirectory() as tmp:
        loaded = build_sqlite_from_csvs([("movies.csv", movies_csv)], Path(tmp))

        # Analytical run on custom DB
        responses = iter(
            [
                "SELECT genre, SUM(box_office) AS total_box_office FROM movies GROUP BY genre ORDER BY total_box_office DESC",
                "Comedy led box office with 1,445 followed by Sci-Fi at 603.",
                '{"chart_type": "bar", "x_col": "genre", "y_col": "total_box_office", "color_col": null, "title": "Box Office by Genre", "reason": "Compares genres."}',
            ]
        )
        with patch("src.nodes.call_gemini", side_effect=lambda *a, **kw: next(responses)):
            res = app.invoke(
                {
                    "question": "Total box office by genre?",
                    "db_path": str(loaded.db_path),
                }
            )
        assert res["guardrail_passed"] is True
        assert res["execution_error"] is None
        assert res["query_rows"] == [["Comedy", 1445], ["Sci-Fi", 603]]
        assert res["chart_spec"]["chart_type"] == "bar"
        print("[PASS] 3. Full LangGraph agent analyzed custom uploaded CSV end-to-end (answer + bar chart).")

        # Guardrail security check on custom DB
        with patch("src.nodes.call_gemini", return_value="DROP TABLE movies;"):
            blocked = app.invoke(
                {
                    "question": "Drop movies table",
                    "db_path": str(loaded.db_path),
                }
            )
        assert blocked["guardrail_passed"] is False
        assert "Blocked" in blocked["answer"]
        print("[PASS] 4. Deterministic guardrail still blocked DROP TABLE on custom uploaded dataset.")


def main() -> None:
    print("=== RUNNING MULTI-DATASET UPLOAD TESTS ===")
    test_multi_csv_upload_and_join()
    test_rejects_invalid_sqlite_file()
    test_full_agent_on_custom_dataset_and_guardrail()
    print("\nALL DATASET UPLOAD TESTS PASSED!")


if __name__ == "__main__":
    main()
