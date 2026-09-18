"""Deterministic console report renderer using rich."""

from io import StringIO
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from odoo_migrator.domain.report import MigrationReport


def render_console_report(report: MigrationReport, console: Console | None = None) -> str:
    """
    Render a human-readable, deterministic console report.
    Returns the string representation of the report.
    """
    report.sort_findings()
    summary = report.compute_summary()

    string_io = StringIO()
    output_console = console or Console(file=string_io, force_terminal=False, color_system=None)

    # 1. Header
    title = f"Odoo Migration Analysis (v{report.from_version} -> v{report.to_version})"
    output_console.print(Panel(f"[bold]{title}[/bold]", expand=False))

    # 2. Summary Table
    summary_table = Table(title="Migration Summary", show_header=True, header_style="bold magenta")
    summary_table.add_column("Category", style="cyan")
    summary_table.add_column("Count", justify="right", style="bold")

    summary_table.add_row("CONFIRMED BLOCKERS", str(summary.get("confirmed_blockers", 0)))
    summary_table.add_row("HIGH-CONFIDENCE REVIEW", str(summary.get("high_confidence_review", 0)))
    summary_table.add_row("DEPRECATIONS", str(summary.get("deprecations", 0)))
    summary_table.add_row("TEST-ONLY", str(summary.get("test_only", 0)))
    summary_table.add_row("DEMO-ONLY", str(summary.get("demo_only", 0)))
    summary_table.add_row("VENDOR / IGNORED", str(summary.get("vendor_ignored", 0)))
    summary_table.add_row("SAFE FIXES AVAILABLE", str(summary.get("safe_fixes_available", 0)))
    summary_table.add_row("TOTAL FINDINGS", str(summary.get("total", 0)), style="bold underline")

    output_console.print(summary_table)

    # 3. Findings list
    if not report.findings:
        output_console.print("\n[green]No migration findings detected.[/green]\n")
    else:
        output_console.print(f"\n[bold]Findings ({len(report.findings)} total):[/bold]\n")
        findings_table = Table(show_header=True, header_style="bold blue")
        findings_table.add_column("Rank", justify="right", width=4)
        findings_table.add_column("Impact", style="bold")
        findings_table.add_column("Conf.", style="italic")
        findings_table.add_column("Scope")
        findings_table.add_column("Location (Path:Line)")
        findings_table.add_column("Rule ID & Title")

        for idx, f in enumerate(report.findings, start=1):
            loc = f"{f.file_path}:{f.start_line}"
            rule_info = f"{f.rule_id}\n{f.title}"
            findings_table.add_row(
                str(idx),
                f.impact.value.upper(),
                f.confidence.value,
                f.scope.value,
                loc,
                rule_info,
            )

        output_console.print(findings_table)

    return string_io.getvalue()
