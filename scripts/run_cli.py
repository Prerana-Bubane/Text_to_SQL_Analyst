"""
Simple CLI runner for testing the LangGraph Text-to-SQL agent live via app.stream().

Usage:
  python scripts/run_cli.py "Which product category had the biggest revenue drop in Q3 2025?"
  python scripts/run_cli.py   (interactive mode)
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.graph import app


def run_question(question: str) -> None:
    print("\n" + "=" * 72)
    print(f"QUESTION: {question}")
    print("=" * 72)

    for step_output in app.stream({"question": question}, stream_mode="updates"):
        for node_name, updates in step_output.items():
            print(f"\n--- [Node: {node_name}] ---")
            if node_name == "schema":
                table_count = updates["schema"].count("Table: ")
                print(f"Discovered {table_count} tables dynamically from SQLite.")
            elif node_name == "generate_sql":
                print("Generated SQL:")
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


def main() -> None:
    if len(sys.argv) > 1:
        question = " ".join(sys.argv[1:])
        run_question(question)
        return

    print("Text-to-SQL Analyst Agent (Step 3 - With Guardrails)")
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
        run_question(question)


if __name__ == "__main__":
    main()
