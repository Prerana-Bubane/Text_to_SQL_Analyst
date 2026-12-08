"""
Automatic Plotly chart decision validation and rendering helpers.

Design:
1. Deterministic pre-filter skips LLM calls when a chart clearly cannot help
   (blocked query, execution error, < 2 rows, < 2 columns, or no numeric columns).
2. LLM proposes a structured JSON chart spec: {chart_type, x_col, y_col, color_col, title, reason}.
3. Deterministic Python validator verifies every column name & data type before
   rendering with Plotly so malformed LLM JSON never crashes the agent.
"""

import json
import re
from typing import Any, Optional

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go


def _pretty_label(col_name: str) -> str:
    """Turn snake_case SQL aliases like `net_revenue` into `Net Revenue`."""
    return col_name.replace("_", " ").strip().title()


def rows_to_dataframe(columns: list[str], rows: list[list[Any]]) -> pd.DataFrame:
    """Convert SQL result columns and rows into a clean Pandas DataFrame."""
    if not columns:
        return pd.DataFrame()
    return pd.DataFrame(rows, columns=columns)


def find_numeric_columns(df: pd.DataFrame) -> list[str]:
    """Return column names that contain numeric (or numeric-coercible) values."""
    numeric_cols: list[str] = []
    for col in df.columns:
        if pd.api.types.is_bool_dtype(df[col]):
            continue
        if pd.api.types.is_numeric_dtype(df[col]):
            if df[col].notna().any():
                numeric_cols.append(col)
            continue
        # Handle numeric strings occasionally returned by SQL expressions
        coerced = pd.to_numeric(df[col], errors="coerce")
        if coerced.notna().sum() >= max(1, int(0.8 * len(df))):
            numeric_cols.append(col)
    return numeric_cols


def parse_chart_spec_json(raw_text: str) -> dict[str, Any]:
    """Parse JSON from Gemini output, stripping markdown fences if present."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)```", cleaned, flags=re.IGNORECASE | re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    # Fallback: extract first {...} object if extra prose surrounded it
    if not cleaned.startswith("{"):
        brace_match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(0)

    return json.loads(cleaned)


def build_plotly_figure(
    df: pd.DataFrame,
    spec: dict[str, Any],
) -> tuple[dict[str, Any], Optional[go.Figure]]:
    """
    Validate a proposed chart specification against `df` and render a Plotly Figure.

    Returns (validated_spec, figure_or_none).
    Never raises on bad LLM column suggestions—degrades safely to chart_type='none'.
    """
    chart_type = str(spec.get("chart_type", "none")).strip().lower()
    reason = str(spec.get("reason", "")).strip() or "Chart decision completed."

    if chart_type not in {"bar", "line", "none"}:
        return {
            "chart_type": "none",
            "x_col": None,
            "y_col": None,
            "color_col": None,
            "title": "",
            "reason": f"Unsupported chart type '{chart_type}'; skipped chart.",
        }, None

    if chart_type == "none":
        return {
            "chart_type": "none",
            "x_col": None,
            "y_col": None,
            "color_col": None,
            "title": "",
            "reason": reason,
        }, None

    x_col = spec.get("x_col")
    y_col = spec.get("y_col")
    color_col = spec.get("color_col") or None
    title = str(spec.get("title", "")).strip()

    if not x_col or x_col not in df.columns:
        return {
            "chart_type": "none",
            "x_col": None,
            "y_col": None,
            "color_col": None,
            "title": "",
            "reason": f"Proposed x_col '{x_col}' not found in query results; skipped chart.",
        }, None

    if not y_col or y_col not in df.columns or y_col == x_col:
        return {
            "chart_type": "none",
            "x_col": None,
            "y_col": None,
            "color_col": None,
            "title": "",
            "reason": f"Proposed y_col '{y_col}' is invalid; skipped chart.",
        }, None

    if color_col is not None and (color_col not in df.columns or color_col in {x_col, y_col}):
        color_col = None

    plot_df = df.copy()
    plot_df[y_col] = pd.to_numeric(plot_df[y_col], errors="coerce")
    plot_df = plot_df.dropna(subset=[y_col])

    if len(plot_df) < 2:
        return {
            "chart_type": "none",
            "x_col": None,
            "y_col": None,
            "color_col": None,
            "title": "",
            "reason": "Fewer than 2 numeric data points available after cleaning; skipped chart.",
        }, None

    # Keep categorical/period x-axes readable as strings when appropriate
    if not pd.api.types.is_numeric_dtype(plot_df[x_col]):
        plot_df[x_col] = plot_df[x_col].astype(str)

    # Cap overly dense ungrouped bar charts to top 25 rows for visual clarity
    if chart_type == "bar" and color_col is None and len(plot_df) > 25:
        plot_df = plot_df.head(25)
        reason = f"{reason} (Showing top 25 rows for readability.)"

    if not title:
        title = f"{_pretty_label(y_col)} by {_pretty_label(x_col)}"

    labels = {
        x_col: _pretty_label(x_col),
        y_col: _pretty_label(y_col),
    }
    if color_col:
        labels[color_col] = _pretty_label(color_col)

    if chart_type == "bar":
        fig = px.bar(
            plot_df,
            x=x_col,
            y=y_col,
            color=color_col,
            barmode="group" if color_col else "relative",
            title=title,
            labels=labels,
            template="plotly_white",
        )
    else:  # line
        fig = px.line(
            plot_df,
            x=x_col,
            y=y_col,
            color=color_col,
            markers=True,
            title=title,
            labels=labels,
            template="plotly_white",
        )

    fig.update_layout(
        margin=dict(l=40, r=20, t=55, b=40),
        hovermode="x unified" if chart_type == "line" else "closest",
        legend_title_text=_pretty_label(color_col) if color_col else None,
    )

    validated_spec = {
        "chart_type": chart_type,
        "x_col": x_col,
        "y_col": y_col,
        "color_col": color_col,
        "title": title,
        "reason": reason,
    }
    return validated_spec, fig
