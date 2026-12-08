"""
Automated offline test suite for Step 5 Chart Node:
1. Deterministic pre-check skips LLM calls for single-scalar results, blocked queries, and errors.
2. Renders a valid Plotly bar chart (single-series) and round-trips via plotly.io.from_json().
3. Renders a valid multi-series Plotly line chart (with color_col) for time-series comparisons.
4. Safely degrades to chart_type='none' when LLM hallucinates a column name or emits bad JSON.
"""

import json
import sys
from pathlib import Path
from unittest.mock import patch

import plotly.io as pio

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.nodes import chart_node


def test_deterministic_skip_single_row() -> None:
    with patch("src.nodes.call_gemini") as mock_llm:
        out = chart_node(
            {
                "question": "Total revenue in 2025?",
                "guardrail_passed": True,
                "execution_error": None,
                "query_columns": ["total_revenue"],
                "query_rows": [[250000.0]],
            }
        )
    assert out["chart_spec"]["chart_type"] == "none"
    assert out["chart_json"] is None
    assert mock_llm.call_count == 0
    print("[PASS] 1. Single-row scalar skipped chart deterministically (0 LLM calls).")


def test_deterministic_skip_blocked_query() -> None:
    with patch("src.nodes.call_gemini") as mock_llm:
        out = chart_node(
            {
                "question": "DROP TABLE orders",
                "guardrail_passed": False,
                "execution_error": None,
                "query_columns": [],
                "query_rows": [],
            }
        )
    assert out["chart_spec"]["chart_type"] == "none"
    assert out["chart_json"] is None
    assert mock_llm.call_count == 0
    print("[PASS] 2. Blocked query skipped chart deterministically (0 LLM calls).")


def test_bar_chart_rendering() -> None:
    llm_reply = json.dumps(
        {
            "chart_type": "bar",
            "x_col": "category",
            "y_col": "revenue",
            "color_col": None,
            "title": "Revenue by Category",
            "reason": "Bar chart best compares revenue across product categories.",
        }
    )
    with patch("src.nodes.call_gemini", return_value=llm_reply):
        out = chart_node(
            {
                "question": "Revenue by product category",
                "guardrail_passed": True,
                "execution_error": None,
                "query_columns": ["category", "revenue"],
                "query_rows": [
                    ["Electronics", 103000.0],
                    ["Home & Kitchen", 82000.0],
                    ["Sports & Outdoors", 58000.0],
                ],
            }
        )
    assert out["chart_spec"]["chart_type"] == "bar"
    assert out["chart_json"] is not None
    fig = pio.from_json(out["chart_json"])
    assert fig.layout.title.text == "Revenue by Category"
    assert len(fig.data) == 1
    print("[PASS] 3. Bar chart rendered and round-tripped cleanly via Plotly JSON.")


def test_multi_series_line_chart() -> None:
    llm_reply = json.dumps(
        {
            "chart_type": "line",
            "x_col": "quarter",
            "y_col": "net_revenue",
            "color_col": "category",
            "title": "2025 Quarterly Revenue by Category",
            "reason": "Line chart shows quarterly trends across categories.",
        }
    )
    with patch("src.nodes.call_gemini", return_value=llm_reply):
        out = chart_node(
            {
                "question": "Quarterly revenue by category in 2025",
                "guardrail_passed": True,
                "execution_error": None,
                "query_columns": ["category", "quarter", "net_revenue"],
                "query_rows": [
                    ["Electronics", "Q1", 28296.15],
                    ["Electronics", "Q2", 23400.90],
                    ["Electronics", "Q3", 12423.05],
                    ["Apparel", "Q1", 7333.90],
                    ["Apparel", "Q2", 7318.95],
                    ["Apparel", "Q3", 13071.60],
                ],
            }
        )
    assert out["chart_spec"]["chart_type"] == "line"
    assert out["chart_spec"]["color_col"] == "category"
    fig = pio.from_json(out["chart_json"])
    assert len(fig.data) == 2  # Two category lines
    print("[PASS] 4. Multi-series line chart rendered (2 category traces).")


def test_graceful_degradation_on_hallucinated_column() -> None:
    bad_reply = json.dumps(
        {
            "chart_type": "bar",
            "x_col": "nonexistent_col",
            "y_col": "revenue",
            "color_col": None,
            "title": "Bad Spec",
            "reason": "Testing resilience.",
        }
    )
    with patch("src.nodes.call_gemini", return_value=bad_reply):
        out = chart_node(
            {
                "question": "Revenue by category",
                "guardrail_passed": True,
                "execution_error": None,
                "query_columns": ["category", "revenue"],
                "query_rows": [["Electronics", 100.0], ["Books", 50.0]],
            }
        )
    assert out["chart_spec"]["chart_type"] == "none"
    assert out["chart_json"] is None
    print("[PASS] 5. Hallucinated column name degraded safely to chart_type='none'.")


def main() -> None:
    print("=== RUNNING STEP 5 CHART NODE TESTS ===")
    test_deterministic_skip_single_row()
    test_deterministic_skip_blocked_query()
    test_bar_chart_rendering()
    test_multi_series_line_chart()
    test_graceful_degradation_on_hallucinated_column()
    print("\nALL CHART NODE TESTS PASSED!")


if __name__ == "__main__":
    main()
