"""LangGraph state definition for the Text-to-SQL Data Analyst Agent."""

from typing import Any, Optional, TypedDict


class AttemptRecord(TypedDict):
    attempt: int
    sql: str
    status: str  # "success" | "error" | "suspicious" | "blocked"
    detail: str
    row_count: int


class ChartSpec(TypedDict):
    chart_type: str  # "bar" | "line" | "none"
    x_col: Optional[str]
    y_col: Optional[str]
    color_col: Optional[str]
    title: str
    reason: str


class AgentState(TypedDict, total=False):
    # Input & configuration
    question: str
    max_retries: int
    db_path: Optional[str]  # Optional override for user-uploaded SQLite/CSV datasets

    # Step 1: Dynamic schema discovery
    schema: str

    # Step 2: Generated SQL & self-correction tracking
    sql_query: str
    retry_count: int
    attempt_history: list[AttemptRecord]

    # Step 3: Deterministic SQL guardrail results
    guardrail_passed: bool
    guardrail_reason: str
    guardrail_notes: list[str]
    validated_sql: str

    # Step 4: Execution result (or error / suspicious empty result)
    query_columns: list[str]
    query_rows: list[list[Any]]
    row_count: int
    execution_error: Optional[str]
    suspicious_reason: Optional[str]

    # Step 5: Final plain-English explanation
    answer: str

    # Step 6: Automatic Plotly visualization
    chart_spec: ChartSpec
    chart_json: Optional[str]
