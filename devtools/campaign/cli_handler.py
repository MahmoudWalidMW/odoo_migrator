"""CLI parser and command handlers for `odoo-migrator campaign`."""

import argparse
import json
import os
from pathlib import Path

from rich.console import Console

from odoo_migrator.rules.packs import get_migration_pair_coverage

from .config import (
    DEFAULT_CAMPAIGN_ENV_PATH,
    DEFAULT_CAMPAIGNS_ROOT,
    CampaignEnvironmentConfig,
    OdooVersionEnvironment,
    load_campaign_env,
    save_campaign_env,
)
from .git_isolation import (
    audit_campaign_branch,
    derive_campaign_branch_name,
    evaluate_ready_for_merge,
    prepare_campaign_worktree,
)
from .governor import CampaignGovernor, CampaignStatus, derive_campaign_id
from .reporting import write_campaign_reports


def _add_version_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--from",
        "--from-version",
        dest="from_version",
        type=int,
        default=16,
        help="Source Odoo major version (e.g., 16, 17, 18). Default: 16.",
    )
    parser.add_argument(
        "--to",
        "--to-version",
        dest="to_version",
        type=int,
        default=19,
        help="Target Odoo major version (e.g., 17, 18, 19). Default: 19.",
    )


def register_campaign_subparser(subparsers: argparse._SubParsersAction) -> None:
    campaign_parser = subparsers.add_parser(
        "campaign",
        help="Autonomous fresh-install migration campaign harness across Odoo versions.",
    )
    camp_sub = campaign_parser.add_subparsers(dest="campaign_command", required=True)

    # 1. setup (one-time local Odoo version registry & PostgreSQL setup)
    setup_p = camp_sub.add_parser(
        "setup",
        help="Save local Odoo version registry and PostgreSQL environment settings once.",
    )
    setup_p.add_argument(
        "--discover-root",
        dest="discover_root",
        default=None,
        help="Auto-discover all installed Odoo versions under a workspace root (e.g., /path/to/odoo_versions)",
    )
    setup_p.add_argument(
        "--version",
        dest="target_version",
        type=int,
        default=19,
        help="Odoo version being registered when specifying explicit paths (default: 19)",
    )
    setup_p.add_argument("--from-odoo-conf", dest="odoo_conf", default=None, help="Import settings from an existing Odoo .conf file")
    setup_p.add_argument("--community-path", dest="community_path", default=None, help="Path to local Odoo Community root")
    setup_p.add_argument("--enterprise-path", dest="enterprise_path", default=None, help="Path to local Odoo Enterprise root")
    setup_p.add_argument("--odoo-bin", dest="odoo_bin", default=None, help="Path to local odoo-bin executable")
    setup_p.add_argument("--python-bin", dest="python_bin", default=None, help="Path to local Odoo Python interpreter")
    setup_p.add_argument("--db-host", dest="db_host", default=None)
    setup_p.add_argument("--db-port", dest="db_port", type=int, default=None)
    setup_p.add_argument("--db-user", dest="db_user", default=None)
    setup_p.add_argument("--db-password", dest="db_password", default=None)
    setup_p.add_argument("--env-file", dest="env_file", default=str(DEFAULT_CAMPAIGN_ENV_PATH))

    # 2. run (primary entry point for the complete autonomous workflow)
    run_p = camp_sub.add_parser(
        "run",
        help="Run the complete autonomous migration & fresh-install campaign for --from <src> --to <dst>.",
    )
    run_p.add_argument("target_pos", nargs="?", default=None, help="Optional positional path to original customer custom-addons directory")
    run_p.add_argument("--addons-path", dest="addons_path", default=None, help="Path to original customer custom-addons directory")
    _add_version_args(run_p)
    run_p.add_argument("--campaign-id", dest="campaign_id", default=None)
    run_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))
    run_p.add_argument("--env-file", dest="env_file", default=str(DEFAULT_CAMPAIGN_ENV_PATH))
    run_p.add_argument("--keep-db", action="store_true", help="Keep disposable test DB after run for inspection")

    # 3. init (initialize isolated campaign from customer folder path)
    init_p = camp_sub.add_parser(
        "init",
        help="Initialize an isolated campaign workspace from a customer addons folder.",
    )
    init_p.add_argument("addons_path_pos", nargs="?", default=None, help="Path to original customer custom-addons directory")
    init_p.add_argument("--addons-path", dest="addons_path_opt", default=None, help="Path to original customer custom-addons directory")
    _add_version_args(init_p)
    init_p.add_argument("--campaign-id", dest="campaign_id", default=None)
    init_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))
    init_p.add_argument("--env-file", dest="env_file", default=str(DEFAULT_CAMPAIGN_ENV_PATH))

    # 4. step (low-level command: run one scan -> SAFE_AUTO fix -> fresh Odoo install iteration)
    step_p = camp_sub.add_parser(
        "step",
        help="Run one low-level scan + SAFE_AUTO fixes + fresh Odoo installation iteration on a disposable DB.",
    )
    step_p.add_argument("target_pos", nargs="?", default=None, help="Customer addons path or campaign directory")
    step_p.add_argument("--addons-path", dest="addons_path", default=None, help="Customer addons path or campaign directory")
    _add_version_args(step_p)
    step_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))
    step_p.add_argument("--env-file", dest="env_file", default=str(DEFAULT_CAMPAIGN_ENV_PATH))
    step_p.add_argument("--keep-db", action="store_true", help="Keep disposable test DB after run for inspection")

    # 5. scan-and-fix (reset working copy, apply SAFE_AUTO fixes, replay manual interventions)
    sf_p = camp_sub.add_parser(
        "scan-and-fix",
        help="Reset working copy from baseline, apply SAFE_AUTO fixes, and replay manual interventions.",
    )
    sf_p.add_argument("target", help="Customer addons path or campaign directory")
    _add_version_args(sf_p)
    sf_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))

    # 6. verify-improvement (verify a newly added rule on a fresh working copy)
    ver_p = camp_sub.add_parser(
        "verify-improvement",
        help="Reset working copy and verify that a newly added/updated rule detects (and fixes) the issue.",
    )
    ver_p.add_argument("target", help="Customer addons path or campaign directory")
    _add_version_args(ver_p)
    ver_p.add_argument("--rule-id", required=True, help="Promoted Rule ID to verify on fresh working copy")
    ver_p.add_argument("--incident-id", required=True, help="Persistent incident ID in tests/fixtures/incidents/")
    ver_p.add_argument("--failure-signature", default="", help="Runtime failure signature resolved by this rule")
    ver_p.add_argument("--module", default="", help="Module name where the failure occurred")
    ver_p.add_argument(
        "--change-kind",
        dest="change_kind",
        choices=["new_rule", "modified_rule"],
        default="new_rule",
        help="Whether the rule was newly created ('new_rule') or an existing rule improved ('modified_rule')",
    )
    ver_p.add_argument(
        "--regression-test",
        dest="regression_tests",
        action="append",
        default=[],
        help="Regression test file or test node ID (repeatable)",
    )
    ver_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))

    # 7. apply-manual-intervention (record MANUAL finding & apply controlled working-copy edit)
    man_p = camp_sub.add_parser(
        "apply-manual-intervention",
        help="Record a FixPolicy.MANUAL finding rationale and apply a controlled change to the working copy only.",
    )
    man_p.add_argument("target", help="Customer addons path or campaign directory")
    _add_version_args(man_p)
    man_p.add_argument("--finding", required=True, dest="finding_fingerprint", help="Finding fingerprint from static report")
    man_p.add_argument("--rationale", required=True, help="Documented rationale for manual working-copy adjustment")
    man_p.add_argument("--target-snippet", required=True, help="Exact source snippet to replace in working copy")
    man_p.add_argument("--replacement-snippet", required=True, help="Replacement snippet for working copy")
    man_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))

    # 8. status / report
    st_p = camp_sub.add_parser(
        "status",
        help="Show current campaign state, module statuses, and write final summary reports.",
    )
    st_p.add_argument("target_pos", nargs="?", default=None, help="Customer addons path or campaign directory")
    st_p.add_argument("--addons-path", dest="addons_path", default=None, help="Customer addons path or campaign directory")
    _add_version_args(st_p)
    st_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))

    # 9. prepare-worktree (one-campaign-one-branch isolated Git worktree)
    wt_p = camp_sub.add_parser(
        "prepare-worktree",
        help="Create or reuse an isolated Git worktree on branch campaign/<from>-to-<to>/<campaign-id>.",
    )
    wt_p.add_argument("target_pos", nargs="?", default=None, help="Customer addons path")
    wt_p.add_argument("--addons-path", dest="addons_path", default=None, help="Customer addons path")
    _add_version_args(wt_p)
    wt_p.add_argument("--campaign-id", dest="campaign_id", default=None)
    wt_p.add_argument("--base-ref", dest="base_ref", default="main", help="Base Git ref to branch from (default: main)")
    wt_p.add_argument("--repo-root", dest="repo_root", default=".")
    wt_p.add_argument("--worktrees-root", dest="worktrees_root", default=None)

    # 10. audit-branch (verify branch policy, diff cleanliness, and READY FOR MERGE gates)
    ab_p = camp_sub.add_parser(
        "audit-branch",
        help="Audit campaign branch diff and evaluate READY FOR MERGE gates.",
    )
    ab_p.add_argument("target_pos", nargs="?", default=None, help="Customer addons path or campaign directory")
    ab_p.add_argument("--addons-path", dest="addons_path", default=None, help="Customer addons path or campaign directory")
    _add_version_args(ab_p)
    ab_p.add_argument("--worktree", dest="worktree_dir", default=".", help="Path to campaign Git worktree")
    ab_p.add_argument("--base-ref", dest="base_ref", default="main", help="Base Git ref (default: main)")
    ab_p.add_argument("--tests-passed", dest="tests_passed", action="store_true", help="Confirm required test suite passed")
    ab_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))

    # 11. record-regression-suite (record Migrator regression suite execution result in campaign state)
    reg_p = camp_sub.add_parser(
        "record-regression-suite",
        help="Record the result of running the Migrator regression test suite in campaign_state.json.",
    )
    reg_p.add_argument("target_pos", nargs="?", default=None, help="Customer addons path or campaign directory")
    reg_p.add_argument("--addons-path", dest="addons_path", default=None, help="Customer addons path or campaign directory")
    _add_version_args(reg_p)
    reg_p.add_argument("--passed", dest="passed", action="store_true", help="Mark regression suite as passed")
    reg_p.add_argument("--exit-code", dest="exit_code", type=int, default=0, help="Pytest exit code")
    reg_p.add_argument("--command", dest="suite_command", default="", help="Pytest command executed")
    reg_p.add_argument("--summary", dest="summary", default="", help="Pytest summary line")
    reg_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))

    # 12. record-git-metadata (record branch, commit, PR link, and CI status in campaign state)
    git_p = camp_sub.add_parser(
        "record-git-metadata",
        help="Record Git branch, commit SHA, PR URL, and CI status in campaign_state.json.",
    )
    git_p.add_argument("target_pos", nargs="?", default=None, help="Customer addons path or campaign directory")
    git_p.add_argument("--addons-path", dest="addons_path", default=None, help="Customer addons path or campaign directory")
    _add_version_args(git_p)
    git_p.add_argument("--branch", dest="branch_name", default="", help="Campaign Git branch name")
    git_p.add_argument("--commit", dest="head_commit", default="", help="HEAD commit SHA")
    git_p.add_argument("--pr-url", dest="pr_url", default="", help="Pull Request URL")
    git_p.add_argument("--ci-status", dest="ci_status", default="", help="CI status summary")
    git_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))

    # 13. dashboard (launch local read-only development campaign dashboard)
    dash_p = camp_sub.add_parser(
        "dashboard",
        help="Start the local read-only Development Campaign Dashboard on 127.0.0.1.",
    )
    dash_p.add_argument("--port", dest="port", type=int, default=8766, help="Local port (default: 8766)")
    dash_p.add_argument("--no-open", dest="no_open", action="store_true", help="Do not open browser automatically")
    dash_p.add_argument("--campaigns-root", dest="campaigns_root", default=str(DEFAULT_CAMPAIGNS_ROOT))


def _resolve_target_arg(args: argparse.Namespace) -> str:
    val = (
        getattr(args, "addons_path", None)
        or getattr(args, "addons_path_opt", None)
        or getattr(args, "addons_path_pos", None)
        or getattr(args, "target_pos", None)
        or getattr(args, "target", None)
    )
    if not val:
        raise ValueError("Missing required customer addons path or campaign directory (--addons-path <path>).")
    return str(val)


def _resolve_campaign_dir(
    target: str,
    campaigns_root: str,
    from_version: int = 16,
    to_version: int = 19,
) -> Path:
    p = Path(target).resolve()
    if (p / "campaign_state.json").is_file():
        return p
    cid = derive_campaign_id(p, from_version=from_version, to_version=to_version)
    candidate = (Path(campaigns_root).resolve() / cid).resolve()
    if (candidate / "campaign_state.json").is_file():
        return candidate
    return candidate


def handle_campaign(args: argparse.Namespace) -> int:
    console = Console()
    cmd = args.campaign_command

    try:
        if cmd == "dashboard":
            from .dashboard import launch_campaign_dashboard

            return launch_campaign_dashboard(
                port=int(getattr(args, "port", 8766)),
                no_open=bool(getattr(args, "no_open", False)),
                campaigns_root=getattr(args, "campaigns_root", str(DEFAULT_CAMPAIGNS_ROOT)),
            )

        if cmd == "setup":
            env_file_path = Path(args.env_file).resolve()
            if args.discover_root:
                env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(args.discover_root)
            elif args.odoo_conf:
                env_cfg = CampaignEnvironmentConfig.from_odoo_conf(
                    args.odoo_conf,
                    python_bin=args.python_bin,
                    odoo_bin=args.odoo_bin,
                    community_path=args.community_path,
                    enterprise_path=args.enterprise_path,
                    target_version=int(args.target_version),
                )
            elif env_file_path.is_file():
                env_cfg = load_campaign_env(env_file_path)
            else:
                env_cfg = CampaignEnvironmentConfig(to_version=int(args.target_version))

            target_ver = int(args.target_version)
            if args.community_path or args.odoo_bin or args.python_bin:
                existing = env_cfg.versions.get(
                    target_ver,
                    OdooVersionEnvironment(
                        version=target_ver,
                        community_path=env_cfg.community_path,
                        enterprise_path=env_cfg.enterprise_path,
                        odoo_bin=env_cfg.odoo_bin,
                        python_bin=env_cfg.python_bin,
                        odoo_conf=env_cfg.odoo_conf,
                    ),
                )
                ver_env = OdooVersionEnvironment(
                    version=target_ver,
                    community_path=str(Path(args.community_path).resolve()) if args.community_path else existing.community_path,
                    enterprise_path=(
                        str(Path(args.enterprise_path).resolve())
                        if args.enterprise_path
                        else ("" if args.enterprise_path == "" else existing.enterprise_path)
                    ),
                    odoo_bin=str(Path(args.odoo_bin).resolve()) if args.odoo_bin else existing.odoo_bin,
                    python_bin=os.path.abspath(str(args.python_bin)) if args.python_bin else existing.python_bin,
                    odoo_conf=str(Path(args.odoo_conf).resolve()) if args.odoo_conf else existing.odoo_conf,
                )
                env_cfg.versions[target_ver] = ver_env
                env_cfg.to_version = target_ver
                env_cfg.community_path = ver_env.community_path
                env_cfg.enterprise_path = ver_env.enterprise_path
                env_cfg.odoo_bin = ver_env.odoo_bin
                env_cfg.python_bin = ver_env.python_bin

            if args.db_host:
                env_cfg.db_host = args.db_host
            if args.db_port:
                env_cfg.db_port = args.db_port
            if args.db_user:
                env_cfg.db_user = args.db_user
            if args.db_password is not None:
                env_cfg.db_password = args.db_password

            errors = env_cfg.validate(target_version=env_cfg.to_version)
            for reg_ver, reg_env in sorted(env_cfg.versions.items()):
                errors.extend(reg_env.validate())
            if errors:
                console.print(f"[red]Environment validation failed: {'; '.join(dict.fromkeys(errors))}[/red]")
                return 3

            saved = save_campaign_env(env_cfg, args.env_file)
            reg_versions = sorted(env_cfg.versions.keys())
            console.print(
                f"[bold green]Saved campaign environment configuration to {saved} "
                f"(registered Odoo versions: {reg_versions})[/bold green]"
            )
            return 0

        from_ver = int(getattr(args, "from_version", 16))
        to_ver = int(getattr(args, "to_version", 19))

        if cmd == "prepare-worktree":
            addons_path = _resolve_target_arg(args)
            get_migration_pair_coverage(from_ver, to_ver)
            cid = getattr(args, "campaign_id", None) or derive_campaign_id(
                addons_path,
                from_version=from_ver,
                to_version=to_ver,
            )
            wt_info = prepare_campaign_worktree(
                repo_root=args.repo_root,
                from_version=from_ver,
                to_version=to_ver,
                campaign_id=cid,
                base_ref=args.base_ref,
                worktrees_root=args.worktrees_root,
            )
            print(json.dumps(wt_info, indent=2))
            return 0

        if cmd == "init":
            addons_path = _resolve_target_arg(args)
            get_migration_pair_coverage(from_ver, to_ver)
            base_env = load_campaign_env(args.env_file)
            env_cfg = base_env.for_transition(from_ver, to_ver)
            gov = CampaignGovernor.init_campaign(
                customer_addons_path=addons_path,
                env_cfg=env_cfg,
                campaigns_root=args.campaigns_root,
                campaign_id=args.campaign_id,
            )
            state = gov.load_state()
            write_campaign_reports(state)
            print(json.dumps(state.to_dict(), indent=2))
            return 0

        target_str = _resolve_target_arg(args)
        c_dir = _resolve_campaign_dir(
            target_str,
            getattr(args, "campaigns_root", str(DEFAULT_CAMPAIGNS_ROOT)),
            from_version=from_ver,
            to_version=to_ver,
        )

        if cmd in {"run", "step"} and not (c_dir / "campaign_state.json").is_file():
            get_migration_pair_coverage(from_ver, to_ver)
            base_env = load_campaign_env(args.env_file)
            env_cfg = base_env.for_transition(from_ver, to_ver)
            gov = CampaignGovernor.init_campaign(
                customer_addons_path=target_str,
                env_cfg=env_cfg,
                campaigns_root=args.campaigns_root,
                campaign_id=getattr(args, "campaign_id", None),
            )
        else:
            gov = CampaignGovernor(c_dir)

        if cmd == "scan-and-fix":
            res = gov.run_scan_and_safe_fix()
            state = gov.load_state()
            write_campaign_reports(state)
            print(json.dumps(res, indent=2))
            return 0

        if cmd == "run":
            state = gov.run_campaign(keep_db=bool(getattr(args, "keep_db", False)))
            json_report_path, md_report_path = write_campaign_reports(state)
            last_iter = state.iterations[-1] if state.iterations else None
            payload = {
                "campaign_id": state.config.campaign_id,
                "branch_name": derive_campaign_branch_name(
                    state.config.env.from_version,
                    state.config.env.to_version,
                    state.config.campaign_id,
                ),
                "campaign_dir": str(gov.campaign_dir),
                "from_version": state.config.env.from_version,
                "to_version": state.config.env.to_version,
                "rule_coverage": get_migration_pair_coverage(
                    state.config.env.from_version,
                    state.config.env.to_version,
                ),
                "status": str(state.status.value),
                "stopping_reason": state.stopping_reason,
                "iteration": last_iter.iteration if last_iter else state.current_iteration,
                "verified_installed_modules": last_iter.verified_installed_modules if last_iter else [],
                "failed_modules": last_iter.failed_modules if last_iter else [],
                "module_test_statuses": state.module_test_statuses,
                "failed_test_modules": last_iter.failed_test_modules if last_iter else [],
                "tests_not_run_modules": last_iter.tests_not_run_modules if last_iter else [],
                "total_tests_run": last_iter.total_tests_run if last_iter else 0,
                "at_install_tests_run": last_iter.at_install_tests_run if last_iter else 0,
                "post_install_tests_run": last_iter.post_install_tests_run if last_iter else 0,
                "total_test_failures": last_iter.total_test_failures if last_iter else 0,
                "total_test_errors": last_iter.total_test_errors if last_iter else 0,
                "next_recommended_action": state.next_recommended_action,
                "campaign_state_json": str(gov.state_file),
                "next_action_json": str(gov.next_action_file),
                "latest_static_report_json": str(gov.campaign_dir / "latest_static_report.json"),
                "campaign_report_json": str(json_report_path),
                "campaign_summary_md": str(md_report_path),
            }
            print(json.dumps(payload, indent=2))
            return 0 if state.status is CampaignStatus.COMPLETED_SUCCESS else 1

        if cmd == "step":
            gov.run_scan_and_safe_fix()
            iter_rec = gov.run_install_iteration(keep_db=bool(getattr(args, "keep_db", False)))
            state = gov.load_state()
            json_report_path, md_report_path = write_campaign_reports(state)
            payload = {
                "campaign_id": state.config.campaign_id,
                "branch_name": derive_campaign_branch_name(
                    state.config.env.from_version,
                    state.config.env.to_version,
                    state.config.campaign_id,
                ),
                "campaign_dir": str(gov.campaign_dir),
                "from_version": state.config.env.from_version,
                "to_version": state.config.env.to_version,
                "rule_coverage": get_migration_pair_coverage(
                    state.config.env.from_version,
                    state.config.env.to_version,
                ),
                "status": str(state.status.value),
                "iteration": iter_rec.iteration,
                "verified_installed_modules": iter_rec.verified_installed_modules,
                "failed_modules": iter_rec.failed_modules,
                "module_test_statuses": state.module_test_statuses,
                "failed_test_modules": iter_rec.failed_test_modules,
                "tests_not_run_modules": iter_rec.tests_not_run_modules,
                "total_tests_run": iter_rec.total_tests_run,
                "at_install_tests_run": iter_rec.at_install_tests_run,
                "post_install_tests_run": iter_rec.post_install_tests_run,
                "total_test_failures": iter_rec.total_test_failures,
                "total_test_errors": iter_rec.total_test_errors,
                "next_recommended_action": state.next_recommended_action,
                "campaign_state_json": str(gov.state_file),
                "next_action_json": str(gov.next_action_file),
                "latest_static_report_json": str(gov.campaign_dir / "latest_static_report.json"),
                "campaign_report_json": str(json_report_path),
                "campaign_summary_md": str(md_report_path),
            }
            print(json.dumps(payload, indent=2))
            return 0 if state.status is CampaignStatus.COMPLETED_SUCCESS else 1

        if cmd == "verify-improvement":
            ver_res = gov.record_verified_improvement(
                rule_id=args.rule_id,
                incident_id=args.incident_id,
                failure_signature=args.failure_signature,
                module=args.module,
                change_kind=str(getattr(args, "change_kind", "new_rule")),
                regression_tests=list(getattr(args, "regression_tests", []) or []),
            )
            state = gov.load_state()
            write_campaign_reports(state)
            print(json.dumps(ver_res.to_dict(), indent=2))
            return 0 if ver_res.passed else 4

        if cmd == "apply-manual-intervention":
            rec = gov.apply_manual_intervention(
                finding_fingerprint=args.finding_fingerprint,
                rationale=args.rationale,
                target_snippet=args.target_snippet,
                replacement_snippet=args.replacement_snippet,
            )
            state = gov.load_state()
            write_campaign_reports(state)
            print(json.dumps(rec.to_dict(), indent=2))
            return 0

        if cmd == "record-regression-suite":
            res = gov.record_regression_suite_result(
                passed=bool(getattr(args, "passed", False)) and int(getattr(args, "exit_code", 0)) == 0,
                exit_code=int(getattr(args, "exit_code", 0)),
                command=str(getattr(args, "suite_command", "")),
                summary=str(getattr(args, "summary", "")),
            )
            state = gov.load_state()
            write_campaign_reports(state)
            print(json.dumps(res, indent=2))
            return 0 if res["passed"] else 1

        if cmd == "record-git-metadata":
            meta = gov.record_git_metadata(
                branch_name=str(getattr(args, "branch_name", "")),
                head_commit=str(getattr(args, "head_commit", "")),
                pr_url=str(getattr(args, "pr_url", "")),
                ci_status=str(getattr(args, "ci_status", "")),
            )
            state = gov.load_state()
            write_campaign_reports(state)
            print(json.dumps(meta, indent=2))
            return 0

        if cmd == "audit-branch":
            state = gov.load_state()
            expected_br = derive_campaign_branch_name(
                state.config.env.from_version,
                state.config.env.to_version,
                state.config.campaign_id,
            )
            audit_res = audit_campaign_branch(
                repo_or_worktree=args.worktree_dir,
                expected_branch=expected_br,
                base_ref=args.base_ref,
                customer_addons_path=state.config.customer_addons_path,
            )
            merge_res = evaluate_ready_for_merge(
                state=state,
                branch_audit=audit_res,
                tests_passed=bool(getattr(args, "tests_passed", False)),
            )
            gov.record_git_metadata(
                branch_name=audit_res.get("current_branch") or expected_br,
                head_commit=audit_res.get("head_commit", ""),
                base_ref=args.base_ref,
                branch_audit=audit_res,
                merge_evaluation=merge_res,
            )
            state = gov.load_state()
            write_campaign_reports(state)
            payload = {
                "campaign_id": state.config.campaign_id,
                "branch_audit": audit_res,
                "merge_evaluation": merge_res,
            }
            print(json.dumps(payload, indent=2))
            return 0 if merge_res["ready_for_merge"] else 2

        if cmd == "status":
            state = gov.load_state()
            json_report_path, md_report_path = write_campaign_reports(state)
            payload = {
                "campaign_id": state.config.campaign_id,
                "branch_name": derive_campaign_branch_name(
                    state.config.env.from_version,
                    state.config.env.to_version,
                    state.config.campaign_id,
                ),
                "campaign_dir": str(gov.campaign_dir),
                "from_version": state.config.env.from_version,
                "to_version": state.config.env.to_version,
                "rule_coverage": get_migration_pair_coverage(
                    state.config.env.from_version,
                    state.config.env.to_version,
                ),
                "status": str(state.status.value),
                "stopping_reason": state.stopping_reason,
                "current_iteration": state.current_iteration,
                "module_statuses": state.module_statuses,
                "module_test_statuses": state.module_test_statuses,
                "regression_suite_result": state.regression_suite_result,
                "next_recommended_action": state.next_recommended_action,
                "campaign_state_json": str(gov.state_file),
                "next_action_json": str(gov.next_action_file),
                "latest_static_report_json": str(gov.campaign_dir / "latest_static_report.json"),
                "campaign_report_json": str(json_report_path),
                "campaign_summary_md": str(md_report_path),
            }
            print(json.dumps(payload, indent=2))
            return 0
    except Exception as exc:
        console.print(f"[red]{exc}[/red]")
        return 3

    return 0
