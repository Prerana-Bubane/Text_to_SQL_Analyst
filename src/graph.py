"""
LangGraph workflow definition (Step 3: code-based guardrail conditional routing).

Flow:
  START -> schema -> generate_sql -> guardrail
      |-- (passed)  -> execute_sql -> answer -> END
      |-- (blocked) ----------------> answer -> END
"""

from langgraph.graph import END, START, StateGraph

from src.nodes import (
    answer_node,
    execution_node,
    guardrail_node,
    schema_node,
    sql_generation_node,
)
from src.state import AgentState


def route_after_guardrail(state: AgentState) -> str:
    """Conditional edge: execute only if the deterministic guardrail passed."""
    if state.get("guardrail_passed", False):
        return "execute_sql"
    return "answer"


def build_graph():
    workflow = StateGraph(AgentState)

    workflow.add_node("schema", schema_node)
    workflow.add_node("generate_sql", sql_generation_node)
    workflow.add_node("guardrail", guardrail_node)
    workflow.add_node("execute_sql", execution_node)
    workflow.add_node("answer", answer_node)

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
    workflow.add_edge("execute_sql", "answer")
    workflow.add_edge("answer", END)

    return workflow.compile()


app = build_graph()
