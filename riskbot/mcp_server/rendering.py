"""Markdown rendering of contract objects for MCP resources.

A ``Trace`` is the step-by-step working behind every number Riskbot produces. MCP clients (Claude
Desktop, Claude Code) display resources as text, so traces are rendered as Markdown with display
maths (``$$...$$``) that renderers such as KaTeX or MathJax understand:

* title, model id and trace id;
* assumptions (bullets) and the input summary;
* numbered steps, each with the LaTeX formula, the substitution, the value with its unit,
  an optional per-row table (as a Markdown table) and a note;
* final results, warnings and the input hash that makes the trace reproducible.

Rendering is pure and deterministic: the same trace always gives the same text.
"""

from __future__ import annotations

import json
import math
from typing import Any

from riskbot.contract.types import TableCell, Trace, TraceStep, Unit
from riskbot.mcp_server.escape import md_code, md_text, safe_formula

__all__ = ["format_number", "render_trace", "render_table"]


def format_number(value: float | int | None) -> str:
    """Format a number faithfully for display.

    Uses up to 10 significant digits (``format(v, '.10g')``) so that the printed value matches the
    trace value closely enough for a number verifier, without float noise such as ``0.30000000000000004``.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        return str(value)
    return format(value, ".10g")


def _cell(value: TableCell) -> str:
    """One table cell: numbers formatted, strings escaped for Markdown tables."""
    if value is None:
        return ""
    if isinstance(value, (bool, int, float)):
        return format_number(value)
    return md_text(value)


def render_table(rows: list[dict[str, TableCell]]) -> str:
    """Render a list of row dicts as a Markdown table.

    Columns are the union of the row keys in first-seen order; missing cells are left empty.
    """
    if not rows:
        return "_(empty table)_"
    columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    header = "| " + " | ".join(_cell(c) for c in columns) + " |"
    rule = "| " + " | ".join("---" for _ in columns) + " |"
    body = ["| " + " | ".join(_cell(row.get(c)) for c in columns) + " |" for row in rows]
    return "\n".join([header, rule, *body])


def _unit(unit: Unit | None) -> str:
    return f" {unit.value}" if unit is not None else ""


def _render_step(index: int, step: TraceStep) -> list[str]:
    lines = [f"### {index}. {md_text(step.title)}", "", f"Step id: {md_code(step.id)}", ""]
    formula = safe_formula(step.formula)
    if formula:
        lines += ["$$", formula, "$$", ""]
    if md_text(step.substitution):
        lines += [f"**Substitution:** {md_text(step.substitution)}", ""]
    if step.value is not None:
        lines += [f"**Value:** {format_number(step.value)}{_unit(step.unit)}", ""]
    if step.table:
        lines += [render_table(step.table), ""]
    if md_text(step.note):
        lines += [f"_Note:_ {md_text(step.note)}", ""]
    return lines


def _json_inline(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(value)


def render_trace(trace: Trace) -> str:
    """Render a trace as a self-contained Markdown document."""
    lines: list[str] = [
        f"# {md_text(trace.title)}",
        "",
        f"- Trace id: {md_code(trace.trace_id)}",
        f"- Model: {md_code(trace.model_id)}",
        "",
        "## Assumptions",
        "",
    ]
    lines += [f"- {md_text(a)}" for a in trace.assumptions] or ["- (none stated)"]
    lines.append("")
    if trace.inputs:
        lines += ["## Inputs", ""]
        lines += [f"- {md_code(k)}: {md_code(_json_inline(v))}" for k, v in trace.inputs.items()]
        lines.append("")
    lines += ["## Steps", ""]
    for i, step in enumerate(trace.steps, start=1):
        lines += _render_step(i, step)
    if trace.result:
        lines += ["## Result", "", "| Name | Value |", "| --- | --- |"]
        lines += [f"| {md_code(k)} | {format_number(v)} |" for k, v in trace.result.items()]
        lines.append("")
    lines += ["## Warnings", ""]
    lines += [f"- {md_text(w)}" for w in trace.warnings] or ["- None."]
    lines += ["", "## Input hash", "", md_code(trace.input_hash), ""]
    return "\n".join(lines)
