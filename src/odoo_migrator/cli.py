"""Command-line interface for odoo-migrator."""

import argparse
import difflib
import re
import sys

from rich.console import Console
from rich.table import Table
from rich.text import Text

from odoo_migrator import __version__
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.reporting.console import render_console_report
from odoo_migrator.operations import compute_scan_exit_code, execute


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
    doctor_parser.add_argument(
        "--cache",
        dest="cache_path",
        help="Path to the target index cache file or folder",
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
        default=None,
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
        "--cache",
        dest="cache_path",
        help="Path to the target index cache file or folder",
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
        "--cache",
        dest="cache_path",
        help="Path to the target index cache file or folder",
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

    fix_parser.add_argument("--file", dest="files", action="append", default=[], help="Limit fixes to this file (repeatable)")
    fix_parser.add_argument("--rule", dest="rules", action="append", default=[], help="Limit fixes to this rule (repeatable)")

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
        "--cache",
        dest="cache_path",
        help="Path to the target index cache file or folder",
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

    web_parser = subparsers.add_parser("web", help="Start the local web application")
    web_parser.add_argument("--port", type=int, default=8765)
    web_parser.add_argument("--no-open", action="store_true")
    web_parser.add_argument("--data-dir", default=None)

    from odoo_migrator.campaign.cli_handler import register_campaign_subparser
    register_campaign_subparser(subparsers)
    return parser


def handle_doctor(args: argparse.Namespace) -> int:
    return _run_operation("doctor", args)


def handle_index(args: argparse.Namespace) -> int:
    return _run_operation("index", args)


def handle_scan(args: argparse.Namespace) -> int:
    return _run_operation("scan", args)


def handle_report(args: argparse.Namespace) -> int:
    return _run_operation("report", args)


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
    return _run_operation("validate", args)


def handle_baseline(args: argparse.Namespace) -> int:
    return _run_operation("baseline", args)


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
    return _run_operation("fix", args)



def _run_operation(command: str, args: argparse.Namespace) -> int:
    console = Console()
    try:
        result = execute(command, vars(args))
    except Exception as exc:
        console.print(f"[red]{exc}[/red]")
        return 3
    if result.get("error"):
        console.print(result["error"], style="red", markup=False)
    if "report" in result:
        report = MigrationReport.from_dict(result["report"])
        if getattr(args, "format", "human") == "json":
            if not getattr(args, "output_file", None):
                print(report.to_json())
        else:
            render_console_report(report, console, show_waived=getattr(args, "show_waived", False))
    elif command == "fix":
        table = Table(
            title="Odoo Migrator Fix Results",
            show_header=True,
            header_style="bold cyan",
        )
        table.add_column("File", style="cyan")
        table.add_column("Rule ID", style="bold")
        table.add_column("Status", justify="center")
        table.add_column("Reason")
        for item in result["results"]:
            status = item["status"]
            color = "green" if status == "applied" else "yellow" if status.startswith("skipped") else "red"
            table.add_row(
                item["file_path"],
                item["rule_id"],
                f"[{color}]{status}[/{color}]",
                item["reason"],
            )
        console.print(table)
        if getattr(args, "propose", False):
            for item in result["diffs"]:
                console.print(f"Proposed diff for {item['file_path']}:")
                console.print(_format_colored_diff(item["diff"]))
        table = Table(
            title="Fix Accounting Summary",
            show_header=True,
            header_style="bold magenta",
        )
        table.add_column("Metric", style="bold")
        table.add_column("Count", justify="right")
        propose_mode = bool(getattr(args, "propose", False))
        detected_label = "Findings analyzed"
        proposed_label = "Automatic patches proposed" if propose_mode else "Automatic patches generated"
        files_label = "Files that would change" if propose_mode else "Files modified"
        for key, label in (("findings_detected", detected_label), ("patches_proposed", proposed_label),
                           ("patches_applied", "Patches applied"), ("patches_validated", "Patches validated"),
                           ("patches_rejected", "Patches rejected"), ("files_modified_count", files_label)):
            table.add_row(label, str(result["accounting"][key]))
        if propose_mode:
            table.add_row("Skipped candidates", str(result["accounting"].get("skipped_candidates", 0)))
        console.print(table)
    elif command == "doctor":
        table = Table(
            title="Odoo Migrator Doctor Health Report",
            show_header=True,
            header_style="bold blue",
        )
        table.add_column("Check", style="cyan")
        table.add_column("Status", style="bold")
        table.add_column("Message")
        table.add_column("Details")
        for check in result["checks"]:
            status = "[green]PASS[/green]" if check["passed"] else "[red]FAIL[/red]"
            table.add_row(check["name"], status, check["message"], check["details"])
        console.print(table)
        if result["healthy"]:
            console.print("\n[bold green]Doctor reported all checks passed.[/bold green]")
        else:
            console.print("\n[bold red]Doctor reported issues that need attention.[/bold red]")
    elif command == "baseline":
        console.print(
            f"[bold green]Baseline successfully created with "
            f"{len(result['baseline']['entries'])} waiver(s).[/bold green]"
        )
    else:
        if command == "index":
            table = Table(
                title="Target Source Index Summary",
                show_header=True,
                header_style="bold green",
            )
            table.add_column("Category", style="cyan")
            table.add_column("Count", justify="right", style="bold")
        else:
            table = Table(
                title="Validation Results",
                show_header=True,
                header_style="bold red",
            )
            table.add_column("Category", style="cyan")
            table.add_column("Severity", style="bold")
            table.add_column("Location")
            table.add_column("Message")
        for key, value in result.get("summary", {}).items():
            if command == "index":
                table.add_row(key, str(value))
        if command == "index":
            console.print(table)
        if command == "validate":
            for issue in result.get("issues", []):
                location = issue["file_path"]
                if issue.get("line"):
                    location += f":{issue['line']}"
                severity = issue.get("severity", "error").upper()
                color = "red" if severity == "ERROR" else "yellow"
                table.add_row(
                    issue.get("category", "").upper(),
                    f"[{color}]{severity}[/{color}]",
                    location,
                    issue["message"],
                )
            if result["passed"]:
                console.print("[bold green]Project syntax validation passed.[/bold green]")
            else:
                console.print("[bold red]Project syntax validation failed.[/bold red]")
        if command == "validate":
            # Re-render after adding validation issue rows.
            console.print(table)
    return result["exit_code"]

def main(argv: list[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "web":
        from odoo_migrator.web import launch
        return launch(args.port, args.no_open, args.data_dir)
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
    if args.command == "campaign":
        from odoo_migrator.campaign.cli_handler import handle_campaign
        return handle_campaign(args)

    return 0


if __name__ == "__main__":
    sys.exit(main())
