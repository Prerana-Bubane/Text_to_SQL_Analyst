"""
LangGraph workflow definition (Step 5: Guardrails + Self-Correction Loop + Plotly Chart).

Flow:
  START -> schema -> generate_sql -> guardrail
                        ^               |-- (blocked) ------------------> answer -> chart -> END
                        |               |-- (passed)  -> execute_sql
                        |                                   |-- (ok / max retries) -> answer -> chart -> END
                        +--- (error or suspicious & retries left) ---+
"""

from langgraph.graph import END, START, StateGraph

from src.nodes import (
    DEFAULT_MAX_RETRIES,
    answer_node,
    chart_node,
    execution_node,
    guardrail_node,
    schema_node,
    sql_generation_node,
)
from src.state import AgentState


def route_after_guardrail(state: AgentState) -> str:
    """Conditional edge: execute only if deterministic guardrails passed. Never retry blocks."""
    if state.get("guardrail_passed", False):
        return "execute_sql"
    return "answer"


def route_after_execution(state: AgentState) -> str:
    """
    Conditional edge implementing the agentic self-correction loop:
    - Retry if SQLite raised an error OR returned a suspicious empty/all-NULL result,
      as long as we have retries remaining.
    - Avoid wasting a retry if the model confirmed a 0-row result by returning
      the exact same SQL on consecutive suspicious attempts.
    """
    retry_count = state.get("retry_count", 0)
    max_retries = state.get("max_retries", DEFAULT_MAX_RETRIES)

    if retry_count >= max_retries:
        return "answer"

    if state.get("execution_error"):
        return "generate_sql"

    if state.get("suspicious_reason"):
        history = state.get("attempt_history", [])
        if len(history) >= 2:
            prev_sql = " ".join(history[-2]["sql"].split()).upper()
            curr_sql = " ".join(history[-1]["sql"].split()).upper()
            if prev_sql == curr_sql:
                return "answer"
        return "generate_sql"

    return "answer"


def build_graph():
    workflow = StateGraph(AgentState)

    workflow.add_node("schema", schema_node)
    workflow.add_node("generate_sql", sql_generation_node)
    workflow.add_node("guardrail", guardrail_node)
    workflow.add_node("execute_sql", execution_node)
    workflow.add_node("answer", answer_node)
    workflow.add_node("chart", chart_node)

    workflow.add_edge(START, "schema")
    workflow.add_edge("schema", "generate_sql")
    workflow.add_edge("generate_sql", "guardrail")

    workflow.add_conditional_edges(
        "guardrail",
        route_after_guardrail,
        {
            "execute_sql": "execute_sql",
            "answer": "answer",
        },
    )

    workflow.add_conditional_edges(
        "execute_sql",
        route_after_execution,
        {
            "generate_sql": "generate_sql",
            "answer": "answer",
        },
    )

    workflow.add_edge("answer", "chart")
    workflow.add_edge("chart", END)

    return workflow.compile()


app = build_graph()
