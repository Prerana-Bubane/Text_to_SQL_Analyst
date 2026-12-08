"""LangGraph state definition for the Text-to-SQL Data Analyst Agent."""

from typing import Any, Optional, TypedDict


class AgentState(TypedDict, total=False):
    # Input
    question: str

    # Step 1: Dynamic schema discovery
    schema: str

    # Step 2: Generated SQL
    sql_query: str

    # Step 3: Deterministic SQL guardrail results
    guardrail_passed: bool
    guardrail_reason: str
    guardrail_notes: list[str]
    validated_sql: str

    # Step 4: Execution result (or error)
    query_columns: list[str]
    query_rows: list[list[Any]]
    row_count: int
    execution_error: Optional[str]

    # Step 5: Final plain-English explanation
    answer: str
