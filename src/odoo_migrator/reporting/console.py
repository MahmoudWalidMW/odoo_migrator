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

    # 2. Findings list (rendered first so output stream ends with the summary)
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
        findings_table = Table(
            show_header=True,
            header_style="bold bright_cyan",
            border_style="dim",
        )
        findings_table.add_column("Rank", justify="right", width=4, style="dim")
        findings_table.add_column("Impact")
        findings_table.add_column("Conf.")
        findings_table.add_column("Scope", style="dim")
        findings_table.add_column("Location (Path:Line)")
        findings_table.add_column("Rule ID & Title")
        findings_table.add_column("Status")

        for idx, f in enumerate(displayed_findings, start=1):
            mod_name = f.metadata.get("module") if f.metadata else None
            if mod_name and not f.file_path.startswith(f"{mod_name}/"):
                loc = f"[cyan]{mod_name}[/cyan]/[dim]{f.file_path}[/dim]:[yellow]{f.start_line}[/yellow]"
            else:
                loc = f"[cyan]{f.file_path}[/cyan]:[yellow]{f.start_line}[/yellow]"

            # Format impact with color
            impact_val = f.impact.value.upper()
            if impact_val == "BLOCKER":
                impact_str = f"[bold red]{impact_val}[/bold red]"
            elif impact_val in ("BEHAVIOR", "SECURITY"):
                impact_str = f"[bold yellow]{impact_val}[/bold yellow]"
            elif impact_val == "COMPATIBILITY":
                impact_str = f"[bold cyan]{impact_val}[/bold cyan]"
            elif impact_val == "DEPRECATION":
                impact_str = f"[bold magenta]{impact_val}[/bold magenta]"
            else:
                impact_str = f"[bold]{impact_val}[/bold]"

            # Format confidence with color
            conf_val = f.confidence.value
            if conf_val == "confirmed":
                conf_str = f"[bold red]{conf_val}[/bold red]"
            elif conf_val == "high":
                conf_str = f"[yellow]{conf_val}[/yellow]"
            elif conf_val == "medium":
                conf_str = f"[dim cyan]{conf_val}[/dim cyan]"
            else:
                conf_str = f"[dim]{conf_val}[/dim]"

            rule_info = f"[bold bright_white]{f.rule_id}[/bold bright_white]\n[dim]{f.title}[/dim]"

            # Format status with color
            status_val = f.status.value.upper()
            if status_val == "DETECTED":
                status_str = f"[red]{status_val}[/red]"
            elif status_val == "WAIVED":
                status_str = f"[yellow]{status_val}[/yellow]"
            elif status_val in ("FIXED", "APPLIED"):
                status_str = f"[green]{status_val}[/green]"
            else:
                status_str = status_val

            findings_table.add_row(
                str(idx),
                impact_str,
                conf_str,
                f.scope.value,
                loc,
                rule_info,
                status_str,
            )

        output_console.print(findings_table)

    if report.diagnostics:
        output_console.print(f"\n[bold yellow]Diagnostics ({len(report.diagnostics)}):[/bold yellow]")
        for diag in report.diagnostics:
            code = diag.get("code", "DIAGNOSTIC")
            msg = diag.get("message", "")
            output_console.print(f"  - [{code}] {msg}")

    # 3. 9-Group Summary Table (displayed at the very end for immediate visibility)
    summary_table = Table(
        title="Migration Summary",
        show_header=True,
        header_style="bold magenta",
        border_style="dim",
    )
    summary_table.add_column("Category")
    summary_table.add_column("Count", justify="right", style="bold")

    blockers = summary.get("confirmed_blockers", 0)
    high_conf = summary.get("high_confidence_review", 0)
    behavior = summary.get("behavior_security_review", 0)
    deprecations = summary.get("deprecations", 0)
    test_only = summary.get("test_only", 0)
    demo_only = summary.get("demo_only", 0)
    vendor = summary.get("vendor_description", 0)
    low_conf = summary.get("low_confidence", 0)
    safe_fixes = summary.get("safe_fixes_available", 0)
    total_active = summary.get("total_active", 0)

    summary_table.add_row(
        "[bold red]CONFIRMED BLOCKERS[/bold red]",
        f"[bold red]{blockers}[/bold red]" if blockers else "0",
    )
    summary_table.add_row(
        "[bold yellow]HIGH-CONFIDENCE REVIEW[/bold yellow]",
        f"[bold yellow]{high_conf}[/bold yellow]" if high_conf else "0",
    )
    summary_table.add_row(
        "[bold magenta]BEHAVIOR / SECURITY REVIEW[/bold magenta]",
        f"[bold magenta]{behavior}[/bold magenta]" if behavior else "0",
    )
    summary_table.add_row("DEPRECATIONS", str(deprecations))
    summary_table.add_row("TEST-ONLY", str(test_only))
    summary_table.add_row("DEMO-ONLY", str(demo_only))
    summary_table.add_row("VENDOR / DESCRIPTION", str(vendor))
    summary_table.add_row("LOW-CONFIDENCE", str(low_conf))
    summary_table.add_row(
        "[bold green]SAFE FIXES AVAILABLE[/bold green]",
        f"[bold green]{safe_fixes}[/bold green]" if safe_fixes else "0",
    )
    summary_table.add_row(
        "[bold bright_white]TOTAL ACTIVE FINDINGS[/bold bright_white]",
        f"[bold bright_white]{total_active}[/bold bright_white]",
        style="bold underline",
    )

    if summary.get("total_waived", 0) > 0:
        summary_table.add_row("WAIVED FINDINGS", str(summary.get("total_waived", 0)), style="yellow")

    output_console.print(summary_table)

    return string_io.getvalue()
