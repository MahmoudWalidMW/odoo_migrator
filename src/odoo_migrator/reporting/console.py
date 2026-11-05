"""Deterministic console report renderer using rich."""

from io import StringIO
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from odoo_migrator.domain.enums import FindingStatus
from odoo_migrator.domain.report import MigrationReport


def render_console_report(
    report: MigrationReport,
    console: Console | None = None,
    show_waived: bool = False,
) -> str:
    """
    Render a human-readable, deterministic console report grouped into the 9 canonical categories.
    """
    report.sort_findings()
    summary = report.compute_summary()

    string_io = StringIO()
    output_console = console or Console(file=string_io, force_terminal=False, color_system=None, width=120)

    # 1. Header
    title = f"Odoo Migration Analysis (v{report.from_version} -> v{report.to_version})"
    output_console.print(Panel(f"[bold]{title}[/bold]", expand=False))

    # 2. 9-Group Summary Table
    summary_table = Table(title="Migration Summary", show_header=True, header_style="bold magenta")
    summary_table.add_column("Category", style="cyan")
    summary_table.add_column("Count", justify="right", style="bold")

    summary_table.add_row("CONFIRMED BLOCKERS", str(summary.get("confirmed_blockers", 0)))
    summary_table.add_row("HIGH-CONFIDENCE REVIEW", str(summary.get("high_confidence_review", 0)))
    summary_table.add_row("BEHAVIOR / SECURITY REVIEW", str(summary.get("behavior_security_review", 0)))
    summary_table.add_row("DEPRECATIONS", str(summary.get("deprecations", 0)))
    summary_table.add_row("TEST-ONLY", str(summary.get("test_only", 0)))
    summary_table.add_row("DEMO-ONLY", str(summary.get("demo_only", 0)))
    summary_table.add_row("VENDOR / DESCRIPTION", str(summary.get("vendor_description", 0)))
    summary_table.add_row("LOW-CONFIDENCE", str(summary.get("low_confidence", 0)))
    summary_table.add_row("SAFE FIXES AVAILABLE", str(summary.get("safe_fixes_available", 0)))
    summary_table.add_row("TOTAL ACTIVE FINDINGS", str(summary.get("total_active", 0)), style="bold underline")

    if summary.get("total_waived", 0) > 0:
        summary_table.add_row("WAIVED FINDINGS", str(summary.get("total_waived", 0)), style="yellow")

    output_console.print(summary_table)

    if report.diagnostics:
        output_console.print(f"\n[bold yellow]Diagnostics ({len(report.diagnostics)}):[/bold yellow]")
        for diag in report.diagnostics:
            code = diag.get("code", "DIAGNOSTIC")
            msg = diag.get("message", "")
            output_console.print(f"  - [{code}] {msg}")

    # 3. Findings list
    displayed_findings = [
        f for f in report.findings
        if show_waived or f.status != FindingStatus.WAIVED
    ]

    if not displayed_findings:
        if summary.get("total_waived", 0) > 0 and not show_waived:
            output_console.print("\n[green]No active findings detected.[/green] (Waived findings exist; use --show-waived to view)\n")
        else:
            output_console.print("\n[green]No migration findings detected.[/green]\n")
    else:
        label = "Active Findings" if not show_waived else "Findings (including waived)"
        output_console.print(f"\n[bold]{label} ({len(displayed_findings)} total):[/bold]\n")
        findings_table = Table(show_header=True, header_style="bold blue")
        findings_table.add_column("Rank", justify="right", width=4)
        findings_table.add_column("Impact", style="bold")
        findings_table.add_column("Conf.", style="italic")
        findings_table.add_column("Scope")
        findings_table.add_column("Location (Path:Line)")
        findings_table.add_column("Rule ID & Title")
        findings_table.add_column("Status")

        for idx, f in enumerate(displayed_findings, start=1):
            mod_name = f.metadata.get("module") if f.metadata else None
            if mod_name and not f.file_path.startswith(f"{mod_name}/"):
                loc = f"{mod_name}/{f.file_path}:{f.start_line}"
            else:
                loc = f"{f.file_path}:{f.start_line}"
            rule_info = f"{f.rule_id}\n{f.title}"
            status_str = f.status.value.upper()
            findings_table.add_row(
                str(idx),
                f.impact.value.upper(),
                f.confidence.value,
                f.scope.value,
                loc,
                rule_info,
                status_str,
            )

        output_console.print(findings_table)

    return string_io.getvalue()
