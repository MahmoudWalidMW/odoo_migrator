"""Command-line interface for odoo-migrator."""

import argparse
from pathlib import Path
import sys

from rich.console import Console
from rich.table import Table

from odoo_migrator import __version__
from odoo_migrator.config import ConfigError, load_config, merge_cli_overrides
from odoo_migrator.discovery.addons import discover_addons
from odoo_migrator.discovery.manifests import parse_manifest
from odoo_migrator.doctor import run_doctor
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.reporting.console import render_console_report
from odoo_migrator.reporting.json_report import read_json_report, write_json_report


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="odoo-migrator",
        description="Deterministic offline migration assistant for Odoo custom addons.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # doctor
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Verify environment, dependencies, configuration, and filesystem access.",
    )
    doctor_parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to configuration file",
    )

    # scan
    scan_parser = subparsers.add_parser(
        "scan",
        help="Scan addons for migration issues (read-only).",
    )
    scan_parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to configuration file",
    )
    scan_parser.add_argument(
        "--from",
        dest="from_version",
        type=int,
        help="Source Odoo version (e.g. 16)",
    )
    scan_parser.add_argument(
        "--to",
        dest="to_version",
        type=int,
        help="Target Odoo version (e.g. 19)",
    )
    scan_parser.add_argument(
        "--addons-path",
        dest="addons_paths",
        action="append",
        help="Path to addons directory (can specify multiple)",
    )
    scan_parser.add_argument(
        "--output",
        "-o",
        dest="output_file",
        help="Output path for JSON report",
    )

    # report
    report_parser = subparsers.add_parser(
        "report",
        help="Display or export finding report.",
    )
    report_parser.add_argument(
        "--input",
        "-i",
        dest="input_file",
        help="Path to JSON report file",
    )
    report_parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to configuration file",
    )

    # explain
    explain_parser = subparsers.add_parser(
        "explain",
        help="Explain a migration rule and its rationale.",
    )
    explain_parser.add_argument(
        "rule_id",
        help="Rule identifier to explain",
    )

    return parser


def handle_doctor(args: argparse.Namespace) -> int:
    console = Console()
    report = run_doctor(args.config)

    table = Table(title="Odoo Migrator Doctor", show_header=True, header_style="bold magenta")
    table.add_column("Check", style="cyan")
    table.add_column("Status", justify="center")
    table.add_column("Details")

    for check in report.checks:
        status = "[green]PASS[/green]" if check.passed else "[red]FAIL[/red]"
        table.add_row(check.name, status, check.message)

    console.print(table)
    return 0 if report.is_healthy else 1


def handle_scan(args: argparse.Namespace) -> int:
    console = Console()
    try:
        cfg = load_config(args.config)
        cfg = merge_cli_overrides(cfg, args)
    except ConfigError as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        return 1

    # Discover addons
    discovery = discover_addons(cfg.project.addons_paths)

    report = MigrationReport(
        from_version=cfg.migration.from_version,
        to_version=cfg.migration.to_version,
    )

    # Convert discovery diagnostics into report diagnostics
    for diag in discovery.diagnostics:
        report.diagnostics.append(diag.to_dict())

    # Read manifests of discovered modules
    for mod_name, mod in discovery.modules.items():
        parsed = parse_manifest(mod.manifest_path)
        for diag in parsed.diagnostics:
            report.diagnostics.append(diag.to_dict())

    # Write report
    report_path = Path(cfg.output.json_report)
    write_json_report(report, report_path)

    # Render console output
    console_text = render_console_report(report, console)
    console.print(console_text)
    console.print(f"[dim]Report saved to: {report_path}[/dim]")

    return 0


def handle_report(args: argparse.Namespace) -> int:
    console = Console()
    report_file: Path | None = None

    if args.input_file:
        report_file = Path(args.input_file)
    else:
        try:
            cfg = load_config(args.config)
            report_file = Path(cfg.output.json_report)
        except Exception:
            report_file = Path(".odoo-migrator/report.json")

    if not report_file.exists():
        console.print(f"[red]Report file not found: {report_file}[/red]")
        return 1

    try:
        data = read_json_report(report_file)
    except Exception as e:
        console.print(f"[red]Failed to read report: {e}[/red]")
        return 1

    report = MigrationReport(
        schema_version=data.get("schema_version", 1),
        tool_version=data.get("tool_version", "0.1.0"),
        from_version=data.get("migration", {}).get("from", 16),
        to_version=data.get("migration", {}).get("to", 19),
    )
    console_text = render_console_report(report, console)
    console.print(console_text)
    return 0


def handle_explain(args: argparse.Namespace) -> int:
    console = Console()
    console.print(f"[bold]Rule explanation for:[/bold] {args.rule_id}")
    console.print("Rules engine scheduled for Phase 4.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "doctor":
        return handle_doctor(args)
    if args.command == "scan":
        return handle_scan(args)
    if args.command == "report":
        return handle_report(args)
    if args.command == "explain":
        return handle_explain(args)

    return 0


if __name__ == "__main__":
    sys.exit(main())
