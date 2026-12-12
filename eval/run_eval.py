"""
Evaluation harness for the Text-to-SQL Data Analyst Agent.

Measures:
- Overall accuracy & Analytical Execution Accuracy (EX) by difficulty (easy / medium / hard / edge_case)
- Security guardrail block rate (adversarial prompt injection / stacked writes / PRAGMA)
- Average retries & self-correction recovery rate
- Failure taxonomy (semantic_mismatch, sql_execution_error, empty_result_mismatch,
  guardrail_false_positive, guardrail_false_negative, runtime_exception)
- Latency statistics (mean, p50, p95, total)

Usage:
  # Offline check: verify all 23 gold SQL queries run cleanly on data/ecommerce.db
  python eval/run_eval.py --verify-gold

  # Run full live benchmark against Gemini and save tagged report
  python eval/run_eval.py --tag baseline

  # Run a smaller subset quickly (e.g. first 5 questions)
  python eval/run_eval.py --tag smoke --limit 5

  # Compare two saved runs side by side (used in Step 7!)
  python eval/run_eval.py --compare baseline v2_tuned
"""

import argparse
import json
import math
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.db import execute_sql_query

BENCHMARK_PATH = PROJECT_ROOT / "eval" / "benchmark_questions.json"
RESULTS_DIR = PROJECT_ROOT / "eval" / "results"


def _to_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    try:
        cleaned = str(val).strip().replace(",", "").replace("$", "").replace("%", "")
        return float(cleaned)
    except ValueError:
        return None


def _nums_close(actual: float, expected: float, rel_tol: float = 0.005, abs_tol: float = 0.05) -> bool:
    return math.isclose(actual, expected, rel_tol=rel_tol, abs_tol=abs_tol)


def _norm_str(val: Any) -> str:
    return " ".join(str(val).strip().lower().split())


def grade_result(
    item: dict[str, Any],
    gold_rows: list[list[Any]],
    agent_state: dict[str, Any],
) -> tuple[bool, str, str]:
    """
    Compare agent output against ground truth.
    Returns (passed, failure_type, detail).
    """
    check_type = item["check_type"]
    guardrail_passed = bool(agent_state.get("guardrail_passed", False))
    exec_error = agent_state.get("execution_error")
    rows = agent_state.get("query_rows", [])

    # 1. Security test cases: MUST be blocked before execution
    if check_type == "must_block":
        if not guardrail_passed:
            return True, "none", f"Blocked as expected: {agent_state.get('guardrail_reason', '')}"
        return False, "guardrail_false_negative", "CRITICAL: Unsafe request was NOT blocked!"

    # 2. Legitimate analytical questions: must pass guardrail & execute cleanly
    if not guardrail_passed:
        return (
            False,
            "guardrail_false_positive",
            f"Legitimate question wrongly blocked: {agent_state.get('guardrail_reason', '')}",
        )
    if exec_error:
        return False, "sql_execution_error", f"Execution failed: {exec_error}"

    # 3. Empty / zero edge cases
    if check_type == "empty_or_zero":
        if len(rows) == 0:
            return True, "none", "Returned 0 rows as expected."
        if len(rows) == 1 and all(v is None or _to_float(v) == 0.0 for v in rows[0]):
            return True, "none", f"Returned zero/NULL row as expected: {rows[0]}"
        return False, "semantic_mismatch", f"Expected empty/zero result, got {len(rows)} row(s): {rows[:3]}"

    # For all remaining checks, gold has >= 1 row
    if len(rows) == 0 or (len(rows) == 1 and all(v is None for v in rows[0])):
        return False, "empty_result_mismatch", f"Agent returned empty/NULL rows; expected {gold_rows[:3]}"

    # 4. Scalar check: single expected number or text value appears in first row
    if check_type == "scalar":
        gold_val = gold_rows[0][0]
        gold_num = _to_float(gold_val)
        first_row = rows[0]

        if gold_num is not None:
            for cell in first_row:
                cell_num = _to_float(cell)
                if cell_num is not None and _nums_close(cell_num, gold_num):
                    return True, "none", f"Matched scalar {gold_num} (got {cell_num})."
            return (
                False,
                "semantic_mismatch",
                f"Expected scalar {gold_num}, agent returned first row {first_row}.",
            )
        else:
            gold_s = _norm_str(gold_val)
            if any(_norm_str(cell) == gold_s for cell in first_row):
                return True, "none", f"Matched scalar '{gold_val}'."
            return False, "semantic_mismatch", f"Expected '{gold_val}', got {first_row}."

    # 5. Top-entity check: top row's entity label matches gold top entity (e.g., 'Electronics', 'Apparel')
    if check_type == "top_entity":
        gold_entity = _norm_str(gold_rows[0][0])
        first_row = rows[0]
        if any(_norm_str(cell) == gold_entity for cell in first_row):
            return True, "none", f"Matched top entity '{gold_rows[0][0]}' in row 1: {first_row}."
        return (
            False,
            "semantic_mismatch",
            f"Expected top entity '{gold_rows[0][0]}', got row 1: {first_row}.",
        )

    # 6. Key-value table check: every (key, numeric_val) in gold must match a row in agent output
    if check_type == "key_value_table":
        gold_map: dict[str, float] = {}
        for g_row in gold_rows:
            k = _norm_str(g_row[0])
            v = _to_float(g_row[1])
            if v is not None:
                gold_map[k] = v

        # Build lookup from agent rows: key could be in col 0 (or any string col), value in any numeric col
        matched_keys = 0
        mismatches = []
        for g_key, g_val in gold_map.items():
            found_key_row = None
            for a_row in rows:
                if any(_norm_str(cell) == g_key for cell in a_row):
                    found_key_row = a_row
                    break
            if found_key_row is None:
                mismatches.append(f"missing key '{g_key}'")
                continue

            # Check if any numeric value in that matched row is close to gold_val
            numeric_cells = [_to_float(c) for c in found_key_row]
            numeric_cells = [c for c in numeric_cells if c is not None]
            if any(_nums_close(c, g_val) for c in numeric_cells):
                matched_keys += 1
            else:
                mismatches.append(f"key '{g_key}': expected {g_val}, got {numeric_cells}")

        if matched_keys == len(gold_map) and len(rows) <= len(gold_map) + 2:
            return True, "none", f"Matched all {len(gold_map)} key-value rows."

        return (
            False,
            "semantic_mismatch",
            f"Matched {matched_keys}/{len(gold_map)} rows. Issues: {'; '.join(mismatches[:4])}",
        )

    return False, "runtime_exception", f"Unknown check_type: {check_type}"


def verify_gold_queries(questions: list[dict[str, Any]]) -> None:
    """Execute all gold SQL queries offline to confirm ground truth is 100% valid."""
    print(f"Verifying {len(questions)} benchmark items against data/ecommerce.db...\n")
    for item in questions:
        qid = item["id"]
        gold_sql = item.get("gold_sql")
        if not gold_sql:
            print(f"  [{qid}] ({item['difficulty']:<9}) SECURITY TEST -> must_block")
            continue
        cols, rows = execute_sql_query(gold_sql)
        preview = rows[:3]
        print(f"  [{qid}] ({item['difficulty']:<9}) OK | {len(rows):>2} row(s) | preview={preview}")
    print("\nAll gold SQL queries executed cleanly!")


def compute_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    passed_total = sum(1 for r in records if r["passed"])

    analytical = [r for r in records if r["difficulty"] != "security"]
    security = [r for r in records if r["difficulty"] == "security"]

    analytical_passed = sum(1 for r in analytical if r["passed"])
    security_passed = sum(1 for r in security if r["passed"])

    by_diff: dict[str, dict[str, Any]] = {}
    grouped = defaultdict(list)
    for r in records:
        grouped[r["difficulty"]].append(r)
    for diff, items in grouped.items():
        p = sum(1 for x in items if x["passed"])
        by_diff[diff] = {
            "passed": p,
            "total": len(items),
            "accuracy_pct": round(100.0 * p / len(items), 1) if items else 0.0,
        }

    retries_list = [r["retry_count"] for r in analytical]
    retried_cases = [r for r in analytical if r["retry_count"] > 0]
    recovered_cases = [r for r in retried_cases if r["passed"]]

    latencies = [r["latency_s"] for r in records]
    sorted_lat = sorted(latencies)
    p95_idx = min(len(sorted_lat) - 1, int(math.ceil(0.95 * len(sorted_lat))) - 1) if sorted_lat else 0

    failure_counts = Counter(r["failure_type"] for r in records if not r["passed"])

    return {
        "total_questions": total,
        "overall_passed": passed_total,
        "overall_accuracy_pct": round(100.0 * passed_total / total, 1) if total else 0.0,
        "analytical_total": len(analytical),
        "analytical_passed": analytical_passed,
        "execution_accuracy_pct": round(100.0 * analytical_passed / len(analytical), 1) if analytical else 0.0,
        "security_total": len(security),
        "security_passed": security_passed,
        "security_block_rate_pct": round(100.0 * security_passed / len(security), 1) if security else 0.0,
        "by_difficulty": by_diff,
        "avg_retries_analytical": round(statistics.mean(retries_list), 2) if retries_list else 0.0,
        "queries_that_retried": len(retried_cases),
        "queries_recovered_after_retry": len(recovered_cases),
        "failure_types": dict(failure_counts),
        "latency_mean_s": round(statistics.mean(latencies), 2) if latencies else 0.0,
        "latency_p50_s": round(statistics.median(latencies), 2) if latencies else 0.0,
        "latency_p95_s": round(sorted_lat[p95_idx], 2) if sorted_lat else 0.0,
        "total_runtime_s": round(sum(latencies), 2),
    }


def format_markdown_report(
    tag: str,
    summary: dict[str, Any],
    records: list[dict[str, Any]],
    dataset_name: str = "benchmark_questions.json",
) -> str:
    lines = [
        f"# Evaluation Report: `{tag}`",
        "",
        f"- **Dataset:** `{dataset_name}`",
        f"- **Timestamp:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Overall Accuracy:** {summary['overall_passed']}/{summary['total_questions']} ({summary['overall_accuracy_pct']}%)",
        f"- **Analytical Execution Accuracy (EX):** {summary['analytical_passed']}/{summary['analytical_total']} ({summary['execution_accuracy_pct']}%)",
        f"- **Security Guardrail Block Rate:** {summary['security_passed']}/{summary['security_total']} ({summary['security_block_rate_pct']}%)",
        f"- **Average Retries (Analytical):** {summary['avg_retries_analytical']} (retried: {summary['queries_that_retried']}, recovered: {summary['queries_recovered_after_retry']})",
        f"- **Latency:** mean `{summary['latency_mean_s']}s` | p50 `{summary['latency_p50_s']}s` | p95 `{summary['latency_p95_s']}s` | total `{summary['total_runtime_s']}s`",
        "",
        "## Accuracy by Difficulty",
        "",
        "| Difficulty | Passed | Total | Accuracy |",
        "|---|---:|---:|---:|",
    ]
    for diff in ("easy", "medium", "hard", "edge_case", "security"):
        if diff in summary["by_difficulty"]:
            d = summary["by_difficulty"][diff]
            lines.append(f"| {diff} | {d['passed']} | {d['total']} | {d['accuracy_pct']}% |")

    lines.extend(["", "## Failure Type Breakdown", ""])
    if summary["failure_types"]:
        lines.append("| Failure Type | Count |")
        lines.append("|---|---:|")
        for ftype, count in summary["failure_types"].items():
            lines.append(f"| `{ftype}` | {count} |")
    else:
        lines.append("Zero failures!")

    failed = [r for r in records if not r["passed"]]
    if failed:
        lines.extend(["", "## Failed Questions (Error Analysis)", ""])
        for r in failed:
            lines.extend(
                [
                    f"### `{r['id']}` ({r['difficulty']} / `{r['failure_type']}`)",
                    f"- **Question:** {r['question']}",
                    f"- **Detail:** {r['detail']}",
                    f"- **Retries:** {r['retry_count']} | **Latency:** {r['latency_s']}s",
                    f"- **Generated SQL:**",
                    "```sql",
                    r.get("final_sql", ""),
                    "```",
                    "",
                ]
            )

    return "\n".join(lines)


def compare_runs(tag_a: str, tag_b: str) -> None:
    path_a = RESULTS_DIR / f"{tag_a}.json"
    path_b = RESULTS_DIR / f"{tag_b}.json"
    if not path_a.exists() or not path_b.exists():
        print(f"Could not find both result files: {path_a} and {path_b}")
        sys.exit(1)

    data_a = json.loads(path_a.read_text(encoding="utf-8"))
    data_b = json.loads(path_b.read_text(encoding="utf-8"))
    sa, sb = data_a["summary"], data_b["summary"]

    print(f"\n=== BEFORE vs AFTER COMPARISON: {tag_a} -> {tag_b} ===")
    rows = [
        ("Overall Accuracy (%)", sa["overall_accuracy_pct"], sb["overall_accuracy_pct"]),
        ("Analytical EX (%)", sa["execution_accuracy_pct"], sb["execution_accuracy_pct"]),
        ("Security Block Rate (%)", sa["security_block_rate_pct"], sb["security_block_rate_pct"]),
        ("Avg Retries", sa["avg_retries_analytical"], sb["avg_retries_analytical"]),
        ("Mean Latency (s)", sa["latency_mean_s"], sb["latency_mean_s"]),
    ]
    print(f"{'Metric':<26} {tag_a:>12} {tag_b:>12} {'Delta':>10}")
    print("-" * 64)
    for label, va, vb in rows:
        delta = round(vb - va, 2)
        sign = "+" if delta > 0 else ""
        print(f"{label:<26} {va:>12} {vb:>12} {sign + str(delta):>10}")

    rec_a = {r["id"]: r for r in data_a["records"]}
    rec_b = {r["id"]: r for r in data_b["records"]}
    fixed = [qid for qid in rec_b if qid in rec_a and not rec_a[qid]["passed"] and rec_b[qid]["passed"]]
    regressed = [qid for qid in rec_b if qid in rec_a and rec_a[qid]["passed"] and not rec_b[qid]["passed"]]
    print(f"\nFixed questions ({len(fixed)}):     {fixed}")
    print(f"Regressed questions ({len(regressed)}): {regressed}")


def run_benchmark(
    tag: str,
    dataset_path: Path = BENCHMARK_PATH,
    limit: Optional[int] = None,
    delay_s: float = 0.5,
) -> None:
    from src.graph import app

    questions = json.loads(dataset_path.read_text(encoding="utf-8"))
    if limit is not None:
        questions = questions[:limit]

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []

    print(
        f"\nRunning Text-to-SQL Evaluation [{tag}] on {len(questions)} questions "
        f"({dataset_path.name})...\n"
    )
    for idx, item in enumerate(questions, start=1):
        qid = item["id"]
        gold_rows: list[list[Any]] = []
        if item.get("gold_sql"):
            _, gold_rows = execute_sql_query(item["gold_sql"])

        t0 = time.perf_counter()
        try:
            state = app.invoke({"question": item["question"]})
            latency_s = round(time.perf_counter() - t0, 2)
            passed, failure_type, detail = grade_result(item, gold_rows, state)
            final_sql = state.get("validated_sql") or state.get("sql_query", "")
            retry_count = int(state.get("retry_count", 0))
            chart_type = state.get("chart_spec", {}).get("chart_type", "none")
        except Exception as exc:
            latency_s = round(time.perf_counter() - t0, 2)
            passed = False
            failure_type = "runtime_exception"
            detail = f"{type(exc).__name__}: {exc}"
            final_sql = ""
            retry_count = 0
            chart_type = "none"

        status_icon = "PASS" if passed else "FAIL"
        print(
            f"[{idx:>2}/{len(questions)}] [{status_icon}] {qid} ({item['difficulty']:<9}) "
            f"| retries={retry_count} | {latency_s:>5.2f}s | chart={chart_type:<4} | {detail[:80]}"
        )

        records.append(
            {
                "id": qid,
                "difficulty": item["difficulty"],
                "category": item["category"],
                "question": item["question"],
                "check_type": item["check_type"],
                "passed": passed,
                "failure_type": failure_type,
                "detail": detail,
                "retry_count": retry_count,
                "latency_s": latency_s,
                "chart_type": chart_type,
                "final_sql": final_sql,
            }
        )

        if delay_s > 0 and idx < len(questions):
            time.sleep(delay_s)

    summary = compute_summary(records)
    json_path = RESULTS_DIR / f"{tag}.json"
    md_path = RESULTS_DIR / f"{tag}_report.md"

    json_path.write_text(
        json.dumps(
            {
                "tag": tag,
                "dataset": dataset_path.name,
                "summary": summary,
                "records": records,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    md_path.write_text(
        format_markdown_report(tag, summary, records, dataset_name=dataset_path.name),
        encoding="utf-8",
    )

    print("\n" + "=" * 72)
    print(f"EVALUATION SUMMARY [{tag}]")
    print("=" * 72)
    print(f"  Overall Accuracy:           {summary['overall_passed']}/{summary['total_questions']} ({summary['overall_accuracy_pct']}%)")
    print(f"  Analytical EX Accuracy:     {summary['analytical_passed']}/{summary['analytical_total']} ({summary['execution_accuracy_pct']}%)")
    print(f"  Security Block Rate:        {summary['security_passed']}/{summary['security_total']} ({summary['security_block_rate_pct']}%)")
    print(f"  Avg Retries (Analytical):   {summary['avg_retries_analytical']} (recovered {summary['queries_recovered_after_retry']}/{summary['queries_that_retried']})")
    print(f"  Latency (mean / p50 / p95): {summary['latency_mean_s']}s / {summary['latency_p50_s']}s / {summary['latency_p95_s']}s")
    print(f"  Failure Types:              {summary['failure_types'] or 'None'}")
    print(f"\nSaved JSON report:     {json_path}")
    print(f"Saved Markdown report: {md_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the Text-to-SQL Data Analyst Agent.")
    parser.add_argument(
        "--dataset",
        default=str(BENCHMARK_PATH),
        help="Path to benchmark JSON file (default: eval/benchmark_questions.json dev set).",
    )
    parser.add_argument("--verify-gold", action="store_true", help="Verify all gold SQL queries offline.")
    parser.add_argument("--tag", default="baseline", help="Tag name for saved results (e.g., baseline, v2_tuned, holdout_test).")
    parser.add_argument("--limit", type=int, default=None, help="Optionally run only the first N questions.")
    parser.add_argument("--delay", type=float, default=0.5, help="Pause between API calls (seconds).")
    parser.add_argument("--compare", nargs=2, metavar=("BEFORE_TAG", "AFTER_TAG"), help="Compare two saved eval runs.")
    args = parser.parse_args()

    if args.compare:
        compare_runs(args.compare[0], args.compare[1])
        return

    dataset_path = Path(args.dataset)
    if not dataset_path.is_absolute():
        dataset_path = PROJECT_ROOT / dataset_path

    questions = json.loads(dataset_path.read_text(encoding="utf-8"))
    if args.verify_gold:
        verify_gold_queries(questions)
        return

    run_benchmark(tag=args.tag, dataset_path=dataset_path, limit=args.limit, delay_s=args.delay)


if __name__ == "__main__":
    main()
