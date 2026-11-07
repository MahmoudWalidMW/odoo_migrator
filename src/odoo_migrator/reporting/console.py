"""Deterministic console report renderer using rich."""

from io import StringIO
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from odoo_migrator.domain.enums import FindingStatus
from odoo_migrator.domain.report import MigrationReport, has_safe_automatic_fix


def render_console_report(
    report: MigrationReport,
    console: Console | None = None,
    show_waived: bool = False,
) -> str:
    """
    Render a human-readable deterministic report with separate risk and
    remediation summaries.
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
            header_style="bold cyan",
            border_style="dim",
        )
        findings_table.add_column("Rank", justify="right", width=4, style="dim")
        findings_table.add_column("Impact")
        findings_table.add_column("Conf.")
        findings_table.add_column("Scope", style="dim")
        findings_table.add_column("Location (Path:Line)")
        findings_table.add_column("Rule ID & Title")
        findings_table.add_column("Status", style="dim")

        for idx, f in enumerate(displayed_findings, start=1):
            mod_name = f.metadata.get("module") if f.metadata else None
            if mod_name and not f.file_path.startswith(f"{mod_name}/"):
                loc = f"{mod_name}/{f.file_path}:{f.start_line}"
            else:
                loc = f"{f.file_path}:{f.start_line}"

            impact_val = f.impact.value.upper()
            if impact_val == "BLOCKER":
                impact_str = f"[bold red]{impact_val}[/bold red]"
            elif impact_val in ("BEHAVIOR", "SECURITY"):
                impact_str = f"[yellow]{impact_val}[/yellow]"
            elif impact_val == "COMPATIBILITY":
                impact_str = f"[cyan]{impact_val}[/cyan]"
            else:
                impact_str = impact_val

            conf_val = f.confidence.value
            if conf_val == "confirmed":
                conf_str = f"[red]{conf_val}[/red]"
            elif conf_val == "high":
                conf_str = f"[yellow]{conf_val}[/yellow]"
            else:
                conf_str = f"[dim]{conf_val}[/dim]"

            rule_info = f"[bold]{f.rule_id}[/bold]\n[dim]{f.title}[/dim]"
            status_str = f.status.value.upper()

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
        output_console.print(f"\n[yellow]Diagnostics ({len(report.diagnostics)}):[/yellow]")
        for diag in report.diagnostics:
            code = diag.get("code", "DIAGNOSTIC")
            msg = diag.get("message", "")
            output_console.print(f"  - [{code}] {msg}")

    # 3. Clear, non-overlapping risk and remediation summaries.  Risk groups
    # are mutually exclusive; fixability is an independent facet and is shown
    # separately so a blocker with an automatic fixer is not misleadingly
    # reported as having no safe fix.
    summary_table = Table(
        title="Migration Risk Summary",
        show_header=True,
        header_style="bold cyan",
        border_style="dim",
    )
    summary_table.add_column("Category")
    summary_table.add_column("Count", justify="right")

    blockers = summary.get("confirmed_blockers", 0)
    high_conf = summary.get("high_confidence_review", 0)
    behavior = summary.get("behavior_security_review", 0)
    deprecations = summary.get("deprecations", 0)
    test_only = summary.get("test_only", 0)
    demo_only = summary.get("demo_only", 0)
    vendor = summary.get("vendor_description", 0)
    low_conf = summary.get("low_confidence", 0)
    total_active = summary.get("total_active", 0)
    active_findings = [f for f in report.findings if f.status != FindingStatus.WAIVED]
    safe_auto_fix_candidates = sum(has_safe_automatic_fix(f) for f in active_findings)

    summary_table.add_row(
        "Confirmed migration blockers",
        f"[bold red]{blockers}[/bold red]" if blockers else "0",
    )
    summary_table.add_row(
        "High-confidence review",
        f"[yellow]{high_conf}[/yellow]" if high_conf else "0",
    )
    summary_table.add_row(
        "Behavior or security review",
        f"[yellow]{behavior}[/yellow]" if behavior else "0",
    )
    summary_table.add_row("Deprecated API or behavior", str(deprecations))
    summary_table.add_row("Test-only findings", str(test_only))
    summary_table.add_row("Demo-only findings", str(demo_only))
    summary_table.add_row("Vendor/generated findings", str(vendor))
    summary_table.add_row("Low-confidence findings", str(low_conf))
    summary_table.add_row(
        "Total active findings",
        f"[bold]{total_active}[/bold]",
        style="bold underline",
    )

    if summary.get("total_waived", 0) > 0:
        summary_table.add_row("Waived findings", str(summary.get("total_waived", 0)), style="yellow")

    output_console.print(summary_table)

    remediation_table = Table(
        title="Remediation Summary",
        show_header=True,
        header_style="bold green",
        border_style="dim",
    )
    remediation_table.add_column("Remediation status")
    remediation_table.add_column("Count", justify="right")
    remediation_table.add_row(
        "Auto-fix candidates",
        f"[bold green]{safe_auto_fix_candidates}[/bold green]",
    )
    remediation_table.add_row(
        "Manual review or unsupported fix",
        str(total_active - safe_auto_fix_candidates),
    )
    output_console.print(remediation_table)

    return string_io.getvalue()
