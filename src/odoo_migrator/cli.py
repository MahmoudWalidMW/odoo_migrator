"""Command-line interface for odoo-migrator."""

import argparse
from pathlib import Path
import sys

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from odoo_migrator import __version__
from odoo_migrator.config import ConfigError, load_config, merge_cli_overrides
from odoo_migrator.discovery.addons import discover_addons
from odoo_migrator.discovery.manifests import parse_manifest
from odoo_migrator.doctor import run_doctor
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.reporting.console import render_console_report
from odoo_migrator.reporting.json_report import read_json_report, write_json_report
from odoo_migrator.target_index.builder import build_target_index
from odoo_migrator.target_index.models import SourceOrigin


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

    # index
    index_parser = subparsers.add_parser(
        "index",
        help="Build or update local Odoo 19 target source index.",
    )
    index_parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to configuration file",
    )
    index_parser.add_argument(
        "--community-path",
        dest="community_path",
        help="Path to Odoo 19 Community source tree",
    )
    index_parser.add_argument(
        "--enterprise-path",
        dest="enterprise_path",
        help="Path to Odoo 19 Enterprise source tree",
    )
    index_parser.add_argument(
        "--cache",
        dest="cache_path",
        default=".odoo-migrator/cache/target-v19-index.json",
        help="Path to target index cache file",
    )
    index_parser.add_argument(
        "--force",
        action="store_true",
        help="Force full index rebuild, bypassing cache",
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

    # fix
    fix_parser = subparsers.add_parser(
        "fix",
        help="Apply automated safe migration fixes.",
    )
    fix_mode = fix_parser.add_mutually_exclusive_group(required=True)
    fix_mode.add_argument(
        "--safe",
        action="store_true",
        help="Apply only mechanically safe, allowlisted fixes atomically.",
    )
    fix_mode.add_argument(
        "--propose",
        action="store_true",
        help="Show proposed safe patches without modifying any source files.",
    )
    fix_parser.add_argument(
        "--path",
        dest="target_path",
        default=".",
        help="Path to module or directory to fix (default: current directory)",
    )
    fix_parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="Allow running fixes on a dirty Git worktree.",
    )
    fix_parser.add_argument(
        "--backup-dir",
        default=None,
        help="Directory to save original files before applying fixes.",
    )
    fix_parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to configuration file",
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


def handle_index(args: argparse.Namespace) -> int:
    console = Console()
    try:
        cfg = load_config(args.config)
        cfg = merge_cli_overrides(cfg, args)
    except ConfigError as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        return 1

    community_path = args.community_path or cfg.target.community_path
    enterprise_path = args.enterprise_path or cfg.target.enterprise_path

    if not community_path:
        console.print("[red]Error: Target community path not configured.[/red]")
        console.print("Specify in odoo-migrator.toml under [target] community_path or use --community-path.")
        return 1

    c_path = Path(community_path).resolve()
    if not c_path.exists() or not c_path.is_dir():
        console.print(f"[red]Error: Target community path does not exist:[/red] {community_path}")
        return 1

    e_path = Path(enterprise_path).resolve() if enterprise_path else None
    if e_path and (not e_path.exists() or not e_path.is_dir()):
        console.print(f"[yellow]Warning: Target enterprise path does not exist, skipping enterprise:[/yellow] {enterprise_path}")
        e_path = None

    cache_file = Path(args.cache_path)

    console.print(f"[bold cyan]Indexing Odoo 19 Target Source...[/bold cyan]")
    console.print(f"  Community:  {c_path}")
    if e_path:
        console.print(f"  Enterprise: {e_path}")
    console.print(f"  Cache file: {cache_file}")

    target_index = build_target_index(
        community_root=c_path,
        enterprise_root=e_path,
        cache_path=cache_file,
        force_rebuild=args.force,
        is_complete_target=True,
    )

    # Compute summary counts
    c_modules = sum(1 for m in target_index.modules.values() if m.origin == SourceOrigin.COMMUNITY)
    e_modules = sum(1 for m in target_index.modules.values() if m.origin == SourceOrigin.ENTERPRISE)
    models_count = len(target_index.models)
    fields_count = sum(len(fdict) for fdict in target_index.data.fields.values())
    methods_count = sum(len(mdict) for mdict in target_index.data.methods.values())
    xmlids_count = len(target_index.xmlids)
    views_count = len(target_index.views)
    assets_count = len(target_index.data.assets)

    table = Table(title="Target Source Index Summary", show_header=True, header_style="bold green")
    table.add_column("Category", style="cyan")
    table.add_column("Count", justify="right", style="bold")

    table.add_row("Target Odoo Version", "19")
    table.add_row("Community modules indexed", str(c_modules))
    table.add_row("Enterprise modules indexed", str(e_modules))
    table.add_row("Models", str(models_count))
    table.add_row("Fields", str(fields_count))
    table.add_row("Methods", str(methods_count))
    table.add_row("XML IDs", str(xmlids_count))
    table.add_row("Views", str(views_count))
    table.add_row("Assets", str(assets_count))
    table.add_row("Cache", str(cache_file))

    console.print(table)

    if target_index.diagnostics:
        console.print(f"[yellow]Diagnostics recorded:[/yellow] {len(target_index.diagnostics)}")

    return 0


def handle_scan(args: argparse.Namespace) -> int:
    console = Console()
    try:
        cfg = load_config(args.config)
        cfg = merge_cli_overrides(cfg, args)
    except ConfigError as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        return 1

    discovery = discover_addons(cfg.project.addons_paths)

    report = MigrationReport(
        from_version=cfg.migration.from_version,
        to_version=cfg.migration.to_version,
    )

    for diag in discovery.diagnostics:
        report.diagnostics.append(diag.to_dict())

    for mod_name, mod in discovery.modules.items():
        parsed = parse_manifest(mod.manifest_path)
        for diag in parsed.diagnostics:
            report.diagnostics.append(diag.to_dict())

    report_path = Path(cfg.output.json_report)
    write_json_report(report, report_path)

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
    from odoo_migrator.rules import get_starter_rule_registry

    registry = get_starter_rule_registry()
    rule = registry.get(args.rule_id)
    if not rule:
        console.print(f"[red]Error: Unknown rule ID: '{args.rule_id}'[/red]")
        return 1

    table = Table(title=f"Rule: {rule.rule_id}", show_header=True, header_style="bold cyan")
    table.add_column("Property", style="bold cyan")
    table.add_column("Value")

    table.add_row("Rule ID", rule.rule_id)
    table.add_row("Title", rule.title)
    table.add_row("Lifecycle", rule.lifecycle.value)
    table.add_row("Transition", f"{rule.from_min}..{rule.from_max} -> {rule.to_min}..{rule.to_max}")
    table.add_row("Packs", ", ".join(rule.packs))
    table.add_row("Observation Kinds", ", ".join(rule.observation_kinds))
    table.add_row("Scopes", ", ".join(s.value for s in rule.scopes))
    table.add_row("Impact", rule.impact.value)
    table.add_row("Confidence", rule.confidence.value)
    table.add_row("Fix Policy", rule.fix_policy.value)
    table.add_row("Fix Risk", rule.fix_risk.value)
    table.add_row("Evaluator", rule.evaluator_id)
    table.add_row("Evidence Requirements", ", ".join(e.value for e in rule.evidence_requirements))
    table.add_row("Positive Fixtures", "\n".join(rule.positive_fixtures) or "None")
    table.add_row("Negative Fixtures", "\n".join(rule.negative_fixtures) or "None")
    table.add_row("Explanation (Why)", rule.explanation)
    table.add_row("Suggestion", rule.suggestion)

    console.print(table)
    return 0


def handle_fix(args: argparse.Namespace) -> int:
    console = Console()
    target_path = Path(args.target_path).resolve()
    if not target_path.exists():
        console.print(f"[red]Target path does not exist: {target_path}[/red]")
        return 1

    from odoo_migrator.fixers import FixEngine, FixStatus
    from odoo_migrator.rules import build_starter_evaluator_registry, get_starter_rule_registry
    from odoo_migrator.rules.engine import RuleEngine
    from odoo_migrator.scanners import ScannerOrchestrator

    rules = get_starter_rule_registry()
    rule_engine = RuleEngine(rules, evaluators=build_starter_evaluator_registry())

    # Canonical Phase 1/3 scanner orchestration
    orchestrator = ScannerOrchestrator()
    obs, diagnostics = orchestrator.scan_path(target_path, absolute_paths=True)
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    engine = FixEngine(rule_registry=rules)
    results, accounting = engine.run(
        findings,
        safe=args.safe,
        propose=args.propose,
        allow_dirty=args.allow_dirty,
        backup_dir=args.backup_dir,
    )

    # Render results table
    table = Table(title="Odoo Migrator Fix Results", show_header=True, header_style="bold cyan")
    table.add_column("File", style="cyan")
    table.add_column("Rule ID", style="bold")
    table.add_column("Status", justify="center")
    table.add_column("Reason")

    for res in results:
        status_color = "green" if res.status == FixStatus.APPLIED else "yellow" if "skipped" in res.status.value else "red"
        table.add_row(
            res.file_path,
            res.rule_id,
            f"[{status_color}]{res.status.value}[/{status_color}]",
            res.reason,
        )

    console.print(table)

    if args.propose:
        for res in results:
            if res.diff:
                console.print(f"\n[bold]Proposed diff for {res.file_path}:[/bold]")
                console.print(res.diff)

    # Render accounting summary table
    acc_table = Table(title="Fix Accounting Summary", show_header=True, header_style="bold magenta")
    acc_table.add_column("Metric", style="bold")
    acc_table.add_column("Count", justify="right")

    acc_table.add_row("Findings detected", str(accounting.findings_detected))
    acc_table.add_row("Patches proposed", str(accounting.patches_proposed))
    acc_table.add_row("Patches applied", str(accounting.patches_applied))
    acc_table.add_row("Patches validated", str(accounting.patches_validated))
    acc_table.add_row("Patches rejected", str(accounting.patches_rejected))
    acc_table.add_row("Files modified", str(accounting.files_modified_count))

    console.print(acc_table)

    has_failures = any(res.status in (FixStatus.FAILED_VALIDATION, FixStatus.FAILED_WRITE) for res in results)
    return 1 if has_failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "doctor":
        return handle_doctor(args)
    if args.command == "index":
        return handle_index(args)
    if args.command == "scan":
        return handle_scan(args)
    if args.command == "report":
        return handle_report(args)
    if args.command == "explain":
        return handle_explain(args)
    if args.command == "fix":
        return handle_fix(args)

    return 0


if __name__ == "__main__":
    sys.exit(main())
