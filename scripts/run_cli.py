"""
CLI runner for testing the LangGraph Text-to-SQL agent live via app.stream().

Usage:
  python scripts/run_cli.py "Show monthly completed revenue in 2025"
  python scripts/run_cli.py --save-chart "Show monthly completed revenue in 2025"
  python scripts/run_cli.py   (interactive mode)
"""

import argparse
import sys
from pathlib import Path

import plotly.io as pio

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.graph import app


def run_question(question: str, save_chart: bool = False) -> None:
    print("\n" + "=" * 72)
    print(f"QUESTION: {question}")
    print("=" * 72)

    for step_output in app.stream({"question": question}, stream_mode="updates"):
        for node_name, updates in step_output.items():
            print(f"\n--- [Node: {node_name}] ---")
            if node_name == "schema":
                table_count = updates["schema"].count("Table: ")
                print(
                    f"Discovered {table_count} tables dynamically from SQLite "
                    f"(max_retries={updates.get('max_retries', 2)})."
                )
            elif node_name == "generate_sql":
                retry_num = updates.get("retry_count", 0)
                label = f"Self-Correction Retry #{retry_num}" if retry_num > 0 else "Initial Attempt"
                print(f"Generated SQL ({label}):")
                print(updates["sql_query"])
            elif node_name == "guardrail":
                status = "PASSED" if updates["guardrail_passed"] else "BLOCKED"
                print(f"Guardrail Status: {status}")
                print(f"Reason: {updates['guardrail_reason']}")
                for note in updates.get("guardrail_notes", []):
                    print(f"  Note: {note}")
                if updates["guardrail_passed"]:
                    print("Validated SQL:")
                    print(updates["validated_sql"])
            elif node_name == "execute_sql":
                if updates.get("execution_error"):
                    print(f"Execution ERROR: {updates['execution_error']}")
                    print("  -> Feeding error back to SQL generator if retries remain...")
                elif updates.get("suspicious_reason"):
                    print(f"Suspicious Result: {updates['suspicious_reason']}")
                    print("  -> Asking SQL generator to double-check filters/joins if retries remain...")
                else:
                    cols = updates["query_columns"]
                    rows = updates["query_rows"]
                    print(f"Returned {updates['row_count']} row(s). Columns: {cols}")
                    for row in rows[:10]:
                        print(f"  {row}")
                    if len(rows) > 10:
                        print(f"  ... ({len(rows) - 10} more rows)")
            elif node_name == "answer":
                print(updates["answer"])
            elif node_name == "chart":
                spec = updates["chart_spec"]
                print(f"Chart Decision: {spec['chart_type'].upper()}")
                print(f"Reason: {spec['reason']}")
                if spec["chart_type"] != "none":
                    print(
                        f"Axes: x='{spec['x_col']}', y='{spec['y_col']}', "
                        f"color='{spec['color_col']}', title='{spec['title']}'"
                    )
                    if save_chart and updates.get("chart_json"):
                        out_path = PROJECT_ROOT / "latest_chart.html"
                        fig = pio.from_json(updates["chart_json"])
                        fig.write_html(out_path)
                        print(f"Saved interactive Plotly chart to: {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Text-to-SQL Data Analyst Agent.")
    parser.add_argument(
        "--save-chart",
        action="store_true",
        help="Save generated Plotly chart to latest_chart.html so you can open it in a browser.",
    )
    parser.add_argument("question", nargs="*", help="Plain-English question to ask the database.")
    args = parser.parse_args()

    if args.question:
        run_question(" ".join(args.question), save_chart=args.save_chart)
        return

    print("Text-to-SQL Analyst Agent (Step 5 - Guardrails + Self-Correction + Plotly Charts)")
    print("Type a question and press Enter (or 'quit' to exit).")
    while True:
        try:
            question = input("\nAsk> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            break
        if not question or question.lower() in {"quit", "exit", "q"}:
            print("Bye!")
            break
        run_question(question, save_chart=args.save_chart)


if __name__ == "__main__":
    main()
