"""Command-line interface for odoo-migrator."""

import argparse
import difflib
from pathlib import Path
import re
import sys

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from odoo_migrator import __version__
from odoo_migrator.analysis import DuplicateModuleError, run_migration_scan
from odoo_migrator.baseline import (
    BaselineIncompatibleError,
    apply_baseline,
    create_baseline,
    load_and_validate_baseline,
)
from odoo_migrator.config import ConfigError, load_config, merge_cli_overrides
from odoo_migrator.discovery.addons import discover_addons
from odoo_migrator.doctor import run_doctor
from odoo_migrator.domain.enums import Confidence, FindingStatus, Impact
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.reporting.console import render_console_report
from odoo_migrator.reporting.json_report import read_json_report, write_json_report
from odoo_migrator.target_index.builder import build_target_index
from odoo_migrator.target_index.models import SourceOrigin
from odoo_migrator.validation import check_idempotence, validate_project_syntax


def compute_scan_exit_code(report: MigrationReport, fail_on: str = "confirmed") -> int:
    """
    Evaluate scan exit code against active findings according to the approved contract:
    - 0: Clean or findings below threshold
    - 1: Review findings meet or cross configured threshold
    - 2: Confirmed blocker exists (dominates all thresholds)
    """
    active_findings = [f for f in report.findings if f.status != FindingStatus.WAIVED]
    if not active_findings:
        return 0

    has_confirmed_blocker = any(
        f.impact == Impact.BLOCKER and f.confidence == Confidence.CONFIRMED
        for f in active_findings
    )
    if has_confirmed_blocker:
        return 2

    if fail_on == "confirmed":
        return 0

    has_high_or_confirmed_review = any(
        f.confidence in (Confidence.HIGH, Confidence.CONFIRMED)
        for f in active_findings
    )
    if fail_on == "high":
        return 1 if has_high_or_confirmed_review else 0

    if fail_on == "review":
        return 1 if active_findings else 0

    return 0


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
        help="Verify environment, dependencies, configuration, and target cache.",
    )
    doctor_parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to configuration file",
    )
    doctor_parser.add_argument(
        "--addons-path",
        dest="addons_paths",
        action="append",
        help="Path to addons directory (can specify multiple)",
    )
    doctor_parser.add_argument(
        "--community-path",
        dest="community_path",
        help="Path to Odoo 19 Community source tree",
    )
    doctor_parser.add_argument(
        "--enterprise-path",
        dest="enterprise_path",
        help="Path to Odoo 19 Enterprise source tree",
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
        "--community-path",
        dest="community_path",
        help="Path to Odoo 19 Community source tree",
    )
    scan_parser.add_argument(
        "--enterprise-path",
        dest="enterprise_path",
        help="Path to Odoo 19 Enterprise source tree",
    )
    scan_parser.add_argument(
        "--format",
        choices=["human", "json"],
        default="human",
        help="Report presentation format (default: human)",
    )
    scan_parser.add_argument(
        "--output",
        "-o",
        dest="output_file",
        help="Output path for JSON report",
    )
    scan_parser.add_argument(
        "--fail-on",
        choices=["confirmed", "high", "review"],
        default="confirmed",
        help="Threshold for exit code failure (default: confirmed)",
    )
    scan_parser.add_argument(
        "--baseline",
        "-b",
        dest="baseline",
        default=None,
        help="Path to baseline file containing waived findings",
    )
    scan_parser.add_argument(
        "--show-waived",
        action="store_true",
        help="Include waived findings in output display",
    )

    # report
    report_parser = subparsers.add_parser(
        "report",
        help="Display or export saved JSON finding report.",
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
    report_parser.add_argument(
        "--show-waived",
        action="store_true",
        help="Include waived findings in console display",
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
        help="Apply safe fixes directly to disk.",
    )
    fix_mode.add_argument(
        "--propose",
        action="store_true",
        help="Generate proposal diffs without modifying files.",
    )
    fix_parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to configuration file",
    )
    fix_parser.add_argument(
        "--addons-path",
        dest="addons_paths",
        action="append",
        help="Path to addons directory (can specify multiple)",
    )
    fix_parser.add_argument(
        "--community-path",
        dest="community_path",
        help="Path to Odoo 19 Community source tree",
    )
    fix_parser.add_argument(
        "--enterprise-path",
        dest="enterprise_path",
        help="Path to Odoo 19 Enterprise source tree",
    )
    fix_parser.add_argument(
        "--from",
        dest="from_version",
        type=int,
        help="Source Odoo version (e.g. 16)",
    )
    fix_parser.add_argument(
        "--to",
        dest="to_version",
        type=int,
        help="Target Odoo version (e.g. 19)",
    )
    fix_parser.add_argument(
        "--path",
        dest="target_path",
        default=None,
        help="Path to module or directory to fix (default: configured addons_paths or current directory)",
    )
    fix_parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="Bypass git clean working tree check",
    )
    fix_parser.add_argument(
        "--backup-dir",
        dest="backup_dir",
        default=None,
        help="Directory to save pre-fix backups",
    )

    # validate
    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate project syntax or fix idempotence (read-only).",
    )
    validate_parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to configuration file",
    )
    validate_parser.add_argument(
        "--addons-path",
        dest="addons_paths",
        action="append",
        help="Path to addons directory (can specify multiple)",
    )
    validate_parser.add_argument(
        "--community-path",
        dest="community_path",
        help="Path to Odoo 19 Community source tree",
    )
    validate_parser.add_argument(
        "--enterprise-path",
        dest="enterprise_path",
        help="Path to Odoo 19 Enterprise source tree",
    )
    validate_parser.add_argument(
        "--from",
        dest="from_version",
        type=int,
        help="Source Odoo version (e.g. 16)",
    )
    validate_parser.add_argument(
        "--to",
        dest="to_version",
        type=int,
        help="Target Odoo version (e.g. 19)",
    )
    validate_parser.add_argument(
        "--idempotence",
        action="store_true",
        help="Verify zero safe fixes remain applicable on already-migrated tree",
    )

    # baseline
    baseline_parser = subparsers.add_parser(
        "baseline",
        help="Manage migration finding baselines and waivers.",
    )
    baseline_subparsers = baseline_parser.add_subparsers(dest="baseline_command", required=True)
    baseline_create_parser = baseline_subparsers.add_parser(
        "create",
        help="Create a baseline file from detected findings.",
    )
    baseline_create_parser.add_argument(
        "--config",
        "-c",
        default=None,
        help="Path to configuration file",
    )
    baseline_create_parser.add_argument(
        "--from",
        dest="from_version",
        type=int,
        help="Source Odoo version (e.g. 16)",
    )
    baseline_create_parser.add_argument(
        "--to",
        dest="to_version",
        type=int,
        help="Target Odoo version (e.g. 19)",
    )
    baseline_create_parser.add_argument(
        "--addons-path",
        dest="addons_paths",
        action="append",
        help="Path to addons directory (can specify multiple)",
    )
    baseline_create_parser.add_argument(
        "--community-path",
        dest="community_path",
        help="Path to Odoo 19 Community source tree",
    )
    baseline_create_parser.add_argument(
        "--enterprise-path",
        dest="enterprise_path",
        help="Path to Odoo 19 Enterprise source tree",
    )
    baseline_create_parser.add_argument(
        "--output",
        "-o",
        dest="output",
        default=".odoo-migrator/baseline.json",
        help="Path for output baseline JSON file",
    )
    baseline_create_parser.add_argument(
        "--reason",
        "-r",
        dest="reason",
        default="",
        help="Mandatory waiver reason for blocker and high-confidence findings",
    )
    baseline_create_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing baseline file",
    )

    return parser


def handle_doctor(args: argparse.Namespace) -> int:
    console = Console()
    report = run_doctor(args.config, cli_overrides=args)

    table = Table(title="Odoo Migrator Doctor Health Report", show_header=True, header_style="bold blue")
    table.add_column("Check", style="cyan")
    table.add_column("Status", style="bold")
    table.add_column("Message")
    table.add_column("Details")

    for check in report.checks:
        status_text = "[green]PASS[/green]" if check.passed else "[red]FAIL[/red]"
        table.add_row(check.name, status_text, check.message, check.details)

    console.print(table)

    if not report.is_healthy:
        console.print("\n[bold red]Doctor reported issues that need attention.[/bold red]")
        return 3

    console.print("\n[bold green]Doctor reported all checks passed.[/bold green]")
    return 0


def handle_index(args: argparse.Namespace) -> int:
    console = Console()
    try:
        cfg = load_config(args.config)
    except ConfigError as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        return 3

    community_path = args.community_path or cfg.target.community_path
    enterprise_path = args.enterprise_path or cfg.target.enterprise_path

    if not community_path:
        console.print("[red]Error: Target community path not configured.[/red]")
        console.print("Specify in odoo-migrator.toml under [target] community_path or use --community-path.")
        return 3

    c_path = Path(community_path).resolve()
    if not c_path.exists() or not c_path.is_dir():
        console.print(f"[red]Error: Target community path does not exist:[/red] {community_path}")
        return 3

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
        return 3

    try:
        report, discovery = run_migration_scan(cfg)
    except DuplicateModuleError as e:
        console.print(f"[red]Discovery error:[/red] {e}")
        return 3
    except Exception as e:
        console.print(f"[red]Scan failed:[/red] {e}")
        return 3

    # Apply baseline if requested
    if getattr(args, "baseline", None):
        baseline_path = Path(args.baseline)
        try:
            baseline = load_and_validate_baseline(
                baseline_path=baseline_path,
                source_version=cfg.migration.from_version,
                target_version=cfg.migration.to_version,
                current_config_fingerprint=report.config_fingerprint,
                current_rule_set_fingerprint=report.rule_set_fingerprint,
            )
            report = apply_baseline(report, baseline, baseline_path=str(baseline_path))
        except BaselineIncompatibleError as e:
            console.print(f"[red]Baseline error:[/red] {e}")
            return 3

    output_fmt = getattr(args, "format", "human")
    output_file = getattr(args, "output_file", None) or getattr(cfg.output, "json_report", None)

    if output_file:
        out_path = Path(output_file)
        if not out_path.is_absolute() and cfg.project.addons_paths:
            out_path = Path(cfg.project.addons_paths[0]).resolve() / out_path
        try:
            write_json_report(report, out_path)
            if output_fmt != "json":
                console.print(f"[dim]JSON report saved to: {out_path}[/dim]")
        except Exception as e:
            console.print(f"[red]Failed to write report:[/red] {e}")
            return 3

    if output_fmt == "json":
        if not output_file:
            print(report.to_json())
    else:
        show_waived = getattr(args, "show_waived", False)
        console_text = render_console_report(report, console, show_waived=show_waived)
        console.print(console_text)

    fail_on = getattr(args, "fail_on", "confirmed")
    return compute_scan_exit_code(report, fail_on=fail_on)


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
        return 3

    try:
        data = read_json_report(report_file)
        report = MigrationReport.from_dict(data)
    except Exception as e:
        console.print(f"[red]Failed to read/parse report: {e}[/red]")
        return 3

    show_waived = getattr(args, "show_waived", False)
    console_text = render_console_report(report, console, show_waived=show_waived)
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


def handle_validate(args: argparse.Namespace) -> int:
    console = Console()
    try:
        cfg = load_config(args.config)
        cfg = merge_cli_overrides(cfg, args)
    except ConfigError as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        return 3

    discovery = discover_addons(cfg.project.addons_paths)
    if discovery.conflicts:
        conflicting = sorted(discovery.conflicts.keys())
        console.print(f"[red]Duplicate module names discovered across addons paths: {', '.join(conflicting)}[/red]")
        return 3

    is_idempotence = getattr(args, "idempotence", False)
    if is_idempotence:
        try:
            report, disc = run_migration_scan(cfg)
        except Exception as e:
            console.print(f"[red]Scan error during idempotence check: {e}[/red]")
            return 3

        module_roots = {mod.name: mod.path for mod in disc.modules.values()}
        issues = check_idempotence(
            findings=report.findings,
            addons_paths=cfg.project.addons_paths,
            module_roots=module_roots,
        )
        if issues:
            console.print(f"\n[bold red]Idempotence Validation Failed: {len(issues)} safe patch(es) still applicable:[/bold red]\n")
            table = Table(show_header=True, header_style="bold red")
            table.add_column("Rule ID", style="bold")
            table.add_column("Location")
            table.add_column("Details")
            for iss in issues:
                table.add_row(iss.code, iss.file_path, iss.message)
            console.print(table)
            return 4

        console.print("[bold green]Idempotence validation passed: 0 safe patches applicable on migrated tree.[/bold green]")
        return 0

    # Target index availability and compatibility check (when target source is configured)
    if cfg.target.community_path:
        cache_path = Path(".odoo-migrator/cache/target-v19-index.json")
        if not cache_path.exists():
            console.print("[red]Target source index cache not found. Run 'odoo-migrator index' first.[/red]")
            return 3
        from odoo_migrator.target_index.cache import get_target_index_fingerprint, load_index_cache
        target_data = load_index_cache(cache_path)
        if target_data is None:
            console.print("[red]Target source index cache is unreadable. Run 'odoo-migrator index --force'.[/red]")
            return 3
        if target_data.metadata.target_version != cfg.migration.to_version:
            console.print(
                f"[red]Target index version ({target_data.metadata.target_version}) does not match "
                f"configured target version ({cfg.migration.to_version}).[/red]"
            )
            return 3
        _, coverage = get_target_index_fingerprint(target_data)
        if coverage == "unknown":
            console.print("[red]Target source index coverage is unknown. Run 'odoo-migrator index --force'.[/red]")
            return 3

    # Project syntax validation
    modules = list(discovery.modules.values())
    validation_report = validate_project_syntax(modules)

    # Git working tree status check (when git available)
    try:
        from odoo_migrator.fixers.git import check_git_clean
        for mod in modules:
            is_clean, git_msg = check_git_clean(mod.path)
            if not is_clean:
                console.print(f"[dim]Note: Git worktree for {mod.name} is dirty ({git_msg})[/dim]")
                break
    except Exception:
        pass

    if not validation_report.passed:
        console.print(f"\n[bold red]Project Syntax Validation Failed: {len(validation_report.issues)} issue(s):[/bold red]\n")
        table = Table(show_header=True, header_style="bold red")
        table.add_column("Category", style="cyan")
        table.add_column("Severity", style="bold")
        table.add_column("Location")
        table.add_column("Message")
        for iss in validation_report.issues:
            loc = f"{iss.file_path}:{iss.line}" if iss.line else iss.file_path
            table.add_row(iss.category.value.upper(), iss.severity.value.upper(), loc, iss.message)
        console.print(table)
        return 4

    files_checked = validation_report.summary.get("total_files_checked", 0)
    console.print(f"[bold green]Project syntax validation passed: {files_checked} files verified across {len(modules)} module(s).[/bold green]")
    return 0


def handle_baseline(args: argparse.Namespace) -> int:
    console = Console()
    if getattr(args, "baseline_command", None) != "create":
        console.print("[red]Unknown baseline command. Supported: 'baseline create'[/red]")
        return 3

    try:
        cfg = load_config(args.config)
        cfg = merge_cli_overrides(cfg, args)
    except ConfigError as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        return 3

    try:
        report, discovery = run_migration_scan(cfg)
    except DuplicateModuleError as e:
        console.print(f"[red]Discovery error:[/red] {e}")
        return 3
    except Exception as e:
        console.print(f"[red]Scan failed:[/red] {e}")
        return 3

    output_path = getattr(args, "output", ".odoo-migrator/baseline.json")
    reason = getattr(args, "reason", "")
    force = getattr(args, "force", False)

    try:
        baseline = create_baseline(
            findings=report.findings,
            output_path=output_path,
            source_version=cfg.migration.from_version,
            target_version=cfg.migration.to_version,
            config_fingerprint=report.config_fingerprint,
            rule_set_fingerprint=report.rule_set_fingerprint,
            reason=reason,
            force=force,
        )
        console.print(
            f"[bold green]Baseline successfully created with {len(baseline.entries)} waiver(s) at: {output_path}[/bold green]"
        )
        return 0
    except (ValueError, FileExistsError) as e:
        console.print(f"[red]Baseline creation failed:[/red] {e}")
        return 3
    except Exception as e:
        console.print(f"[red]Baseline creation error:[/red] {e}")
        return 3


def _append_intraline_pair(styled: Text, rem_line: str, add_line: str) -> tuple[Text, Text]:
    """Build styled Text objects for a paired removed/added line with brighter highlight on changed spans."""
    rem_base = "white on #4a0e0e"
    rem_emph = "bold bright_white on #b51d1d"
    add_base = "white on #0e3b14"
    add_emph = "bold bright_white on #1e8e3e"

    rem_text = Text("-", style=rem_base)
    add_text = Text("+", style=add_base)

    rem_body = rem_line[1:]
    add_body = add_line[1:]
    rem_tokens = re.findall(r"[A-Za-z_]+|\d+|\s+|[^\w\s]", rem_body)
    add_tokens = re.findall(r"[A-Za-z_]+|\d+|\s+|[^\w\s]", add_body)
    matcher = difflib.SequenceMatcher(None, rem_tokens, add_tokens)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        rem_chunk = "".join(rem_tokens[i1:i2])
        add_chunk = "".join(add_tokens[j1:j2])
        if tag == "equal":
            rem_text.append(rem_chunk, style=rem_base)
            add_text.append(add_chunk, style=add_base)
        elif tag == "replace":
            rem_text.append(rem_chunk, style=rem_emph)
            add_text.append(add_chunk, style=add_emph)
        elif tag == "delete":
            rem_text.append(rem_chunk, style=rem_emph)
        elif tag == "insert":
            add_text.append(add_chunk, style=add_emph)
    return rem_text, add_text


def _format_colored_diff(diff_text: str) -> Text:
    """Format unified diff text with terminal background colors and intra-line character highlights."""
    styled = Text()
    lines = diff_text.splitlines(keepends=True)
    idx = 0
    total = len(lines)

    while idx < total:
        line = lines[idx]
        if line.startswith("---") or line.startswith("+++"):
            styled.append(line, style="bold yellow")
            idx += 1
        elif line.startswith("@@"):
            styled.append(line, style="bold cyan on grey19")
            idx += 1
        elif line.startswith("-"):
            rem_block: list[str] = []
            while idx < total and lines[idx].startswith("-") and not lines[idx].startswith("---"):
                rem_block.append(lines[idx])
                idx += 1
            add_block: list[str] = []
            while idx < total and lines[idx].startswith("+") and not lines[idx].startswith("+++"):
                add_block.append(lines[idx])
                idx += 1

            pair_count = min(len(rem_block), len(add_block))
            rem_rendered: list[Text] = []
            add_rendered: list[Text] = []
            for p_idx in range(pair_count):
                r_txt, a_txt = _append_intraline_pair(styled, rem_block[p_idx], add_block[p_idx])
                rem_rendered.append(r_txt)
                add_rendered.append(a_txt)

            for r_txt in rem_rendered:
                styled.append_text(r_txt)
            for extra_rem in rem_block[pair_count:]:
                styled.append(extra_rem, style="bold bright_white on #7a1414")
            for a_txt in add_rendered:
                styled.append_text(a_txt)
            for extra_add in add_block[pair_count:]:
                styled.append(extra_add, style="bold bright_white on #145a24")
        elif line.startswith("+"):
            styled.append(line, style="bold bright_white on #145a24")
            idx += 1
        else:
            styled.append(line, style="dim")
            idx += 1
    return styled


def handle_fix(args: argparse.Namespace) -> int:
    console = Console()
    try:
        cfg = load_config(args.config)
        cfg = merge_cli_overrides(cfg, args)
    except ConfigError as e:
        console.print(f"[red]Configuration error:[/red] {e}")
        return 3

    explicit_target = getattr(args, "target_path", None)
    if explicit_target is not None:
        scan_targets = [Path(explicit_target).resolve()]
    elif getattr(args, "addons_paths", None) or getattr(args, "config", None):
        scan_targets = [Path(p).resolve() for p in cfg.project.addons_paths]
    else:
        scan_targets = [Path(".").resolve()]

    for target_path in scan_targets:
        if not target_path.exists():
            console.print(f"[red]Target path does not exist: {target_path}[/red]")
            return 1

    from odoo_migrator.analysis import build_project_context, resolve_configured_target_index
    from odoo_migrator.fixers import FixEngine, FixStatus
    from odoo_migrator.rules import build_starter_evaluator_registry, get_starter_rule_registry
    from odoo_migrator.rules.engine import RuleEngine
    from odoo_migrator.scanners import ScannerOrchestrator

    rules = get_starter_rule_registry()
    rule_engine = RuleEngine(rules, evaluators=build_starter_evaluator_registry())
    resolved_target_index = resolve_configured_target_index(cfg)

    # Canonical Phase 1/3 scanner orchestration
    orchestrator = ScannerOrchestrator()
    obs = []
    for target_path in scan_targets:
        t_obs, _ = orchestrator.scan_path(target_path, absolute_paths=True)
        obs.extend(t_obs)

    project_context = build_project_context(None, obs)
    findings = rule_engine.evaluate(
        obs,
        resolved_target_index,
        source_version=cfg.migration.from_version,
        target_version=cfg.migration.to_version,
        project_context=project_context,
    )

    engine = FixEngine(
        rule_registry=rules,
        target_index=resolved_target_index,
        project_context=project_context,
    )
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
                console.print(_format_colored_diff(res.diff))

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
    return 4 if has_failures else 0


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
    if args.command == "validate":
        return handle_validate(args)
    if args.command == "baseline":
        return handle_baseline(args)

    return 0


if __name__ == "__main__":
    sys.exit(main())
