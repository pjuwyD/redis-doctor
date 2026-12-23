"""Health panel: score, severity counts, top findings."""

from __future__ import annotations

from rich.console import Group, RenderableType
from rich.rule import Rule
from rich.text import Text

from ...models.finding import Severity
from ...models.report import Report
from ...output.terminal import overview_table
from . import build_panel


def render(report: Report, severity_filter: Severity | None, expanded: bool) -> RenderableType:
    score = report.health_score
    style = "green" if score >= 80 else "yellow" if score >= 50 else "red"
    parts: list[RenderableType] = [
        Text.assemble(("Health score: ", "bold"), (f"{score}/100", f"bold {style}")),
        Text(
            f"{report.summary.critical} critical   "
            f"{report.summary.warning} warning   "
            f"{report.summary.info} info"
        ),
        Text(
            f"{report.server.label}  role {report.server.role}  target {report.target}",
            style="dim",
        ),
    ]
    table = overview_table(report.stats.get("overview"))
    if table is not None:
        parts.append(Rule(style="dim"))
        parts.append(table)
    for p in report.partial:
        parts.append(Text(f"Partly checked, {p.module}: {p.reason}", style="yellow"))
    return build_panel(report, "Health", None, severity_filter, expanded, header=Group(*parts))
