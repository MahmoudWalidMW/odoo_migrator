"""Persistent campaign report builder and sanitizer (JSON + Markdown + Dashboard reconstruction)."""

import json
from pathlib import Path
import re
from typing import Any

from odoo_migrator.domain.enums import FixPolicy
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.fixers.atomic import atomic_write_text
from odoo_migrator.reporting.json_report import read_json_report
from odoo_migrator.rules.packs import get_migration_pair_coverage
from odoo_migrator.rules.starter_rules import get_starter_rule_registry

from .git_isolation import derive_campaign_branch_name, evaluate_ready_for_merge
from .governor import CampaignState, ModuleCampaignStatus
from .interventions import ManualInterventionLedger
from .odoo_harness import ModuleTestValidationStatus
from .workspace import WorkspaceManager


_HOME_PATH_RE = re.compile(r"(/home/[a-zA-Z0-9_.-]+|/Users/[a-zA-Z0-9_.-]+)")
_DB_CRED_RE = re.compile(r"(password\s*=\s*|PGPASSWORD=)[^\s'\"]+", re.IGNORECASE)


def sanitize_campaign_text(
    text: str,
    customer_addons_path: str | Path | None = None,
    working_addons_dir: str | Path | None = None,
) -> str:
    """Sanitize sensitive customer paths, working paths, personal home paths, and DB credentials."""
    if not text:
        return ""
    out = str(text)
    if working_addons_dir:
        w_str = str(Path(working_addons_dir).resolve())
        out = out.replace(w_str, "<WORKING_ADDONS>")
    if customer_addons_path:
        c_str = str(Path(customer_addons_path).resolve())
        out = out.replace(c_str, "<CUSTOMER_ADDONS>")
    out = _HOME_PATH_RE.sub("<HOME>", out)
    out = _DB_CRED_RE.sub(r"\1<REDACTED>", out)
    return out


def _reconstruct_error_history(
    state: CampaignState,
) -> dict[str, Any]:
    """Reconstruct unique runtime/test issues vs repeated occurrences across iterations.

    Never claims an issue is resolved unless a subsequent iteration executed after
    `last_seen_iteration` in which the signature did NOT recur and the module reached
    `verified_installed` (and `MODULE_TESTS_PASSED`/`NO_TESTS_FOUND` for test-phase issues).
    """
    occurrences: list[dict[str, Any]] = []
    by_sig: dict[str, dict[str, Any]] = {}
    cust_path = state.config.customer_addons_path
    work_path = state.config.working_addons_dir

    for it in state.iterations:
        for cf in it.classified_failures:
            ev = cf.get("event", {})
            sig = str(ev.get("failure_signature", "")) or f"iter_{it.iteration}_unknown"
            mod = str(ev.get("module", ""))
            phase = str(ev.get("phase", "install"))
            test_case = str(ev.get("test_case", ""))
            exc_type = str(ev.get("exception_type", ""))
            msg = sanitize_campaign_text(str(ev.get("message", "")), cust_path, work_path)
            tb = sanitize_campaign_text(str(ev.get("sanitized_traceback", "")), cust_path, work_path)
            rel_file = sanitize_campaign_text(str(ev.get("relative_file", "")), cust_path, work_path)
            line_no = int(ev.get("line_number", 0))
            cat = str(cf.get("category", ""))
            rationale = sanitize_campaign_text(str(cf.get("rationale", "")), cust_path, work_path)

            occ = {
                "iteration": it.iteration,
                "timestamp": it.timestamp,
                "failure_signature": sig,
                "module": mod,
                "phase": phase,
                "test_case": test_case,
                "exception_type": exc_type,
                "message": msg,
                "relative_file": rel_file,
                "line_number": line_no,
                "sanitized_traceback": tb,
                "category": cat,
                "rationale": rationale,
                "matched_rule_ids": list(cf.get("matched_rule_ids", [])),
                "matched_finding_fingerprints": list(cf.get("matched_finding_fingerprints", [])),
                "candidate_incident_dir": sanitize_campaign_text(
                    str(cf.get("candidate_incident_dir", "")), cust_path, work_path
                ),
            }
            occurrences.append(occ)

            if sig not in by_sig:
                by_sig[sig] = {
                    "failure_signature": sig,
                    "module": mod,
                    "phase": phase,
                    "test_case": test_case,
                    "exception_type": exc_type,
                    "message": msg,
                    "relative_file": rel_file,
                    "line_number": line_no,
                    "sanitized_traceback": tb,
                    "category": cat,
                    "rationale": rationale,
                    "matched_rule_ids": list(cf.get("matched_rule_ids", [])),
                    "matched_finding_fingerprints": list(cf.get("matched_finding_fingerprints", [])),
                    "first_seen_iteration": it.iteration,
                    "last_seen_iteration": it.iteration,
                    "occurrence_count": 1,
                    "iterations_seen": [it.iteration],
                    "resolution_status": "unresolved",
                    "verified_in_iteration": None,
                }
            else:
                entry = by_sig[sig]
                entry["last_seen_iteration"] = it.iteration
                entry["occurrence_count"] += 1
                if it.iteration not in entry["iterations_seen"]:
                    entry["iterations_seen"].append(it.iteration)

    # Evaluate resolution_status strictly from subsequent verification iterations
    for sig, entry in by_sig.items():
        last_seen = int(entry["last_seen_iteration"])
        mod = entry["module"]
        phase = entry["phase"]
        subsequent_iters = [it for it in state.iterations if it.iteration > last_seen]
        for sub_it in subsequent_iters:
            if sig in sub_it.failure_signatures:
                continue
            mod_installed = (not mod) or (mod in sub_it.verified_installed_modules)
            if not mod_installed:
                continue
            if phase in {"at_install", "post_install"} and mod:
                tst = sub_it.module_test_statuses.get(mod, "")
                if tst not in {
                    ModuleTestValidationStatus.MODULE_TESTS_PASSED.value,
                    ModuleTestValidationStatus.NO_TESTS_FOUND.value,
                }:
                    continue
            entry["resolution_status"] = "verified_resolved"
            entry["verified_in_iteration"] = sub_it.iteration
            break

    unique_list = sorted(
        by_sig.values(),
        key=lambda x: (x["resolution_status"] == "verified_resolved", x["first_seen_iteration"], x["failure_signature"]),
    )
    return {
        "unique_issues_count": len(unique_list),
        "unresolved_issues_count": sum(1 for u in unique_list if u["resolution_status"] != "verified_resolved"),
        "verified_resolved_issues_count": sum(
            1 for u in unique_list if u["resolution_status"] == "verified_resolved"
        ),
        "total_occurrences_count": len(occurrences),
        "unique_issues": unique_list,
        "occurrences": occurrences,
    }


def _load_static_and_safe_fix_data(
    c_dir: Path,
    cust_path: str,
    work_path: str,
    interventions_by_fp: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Load static findings, SAFE_AUTO fixes applied, and MANUAL findings detected."""
    static_findings: list[dict[str, Any]] = []
    manual_findings_detected: list[dict[str, Any]] = []
    safe_auto_fixes_applied: list[dict[str, Any]] = []

    latest_report_path = c_dir / "latest_static_report.json"
    pre_report_path = c_dir / "fresh_pre_fix_report.json"
    safe_fixes_path = c_dir / "latest_safe_fixes.json"

    pre_findings_by_id: dict[str, dict[str, Any]] = {}
    if pre_report_path.is_file():
        try:
            pre_rep = MigrationReport.from_dict(read_json_report(pre_report_path))
            for f in pre_rep.findings:
                fd = f.to_dict()
                fd["file_path"] = sanitize_campaign_text(fd.get("file_path", ""), cust_path, work_path)
                pre_findings_by_id[f.id] = fd
        except Exception:
            pass

    if safe_fixes_path.is_file():
        try:
            sf_raw = json.loads(safe_fixes_path.read_text(encoding="utf-8"))
            for r in sf_raw.get("results", []):
                if r.get("status") == "applied":
                    matched_pre = pre_findings_by_id.get(str(r.get("finding_id", "")), {})
                    safe_auto_fixes_applied.append(
                        {
                            "rule_id": r.get("rule_id", ""),
                            "file_path": sanitize_campaign_text(str(r.get("file_path", "")), cust_path, work_path),
                            "status": r.get("status", "applied"),
                            "reason": sanitize_campaign_text(str(r.get("reason", "")), cust_path, work_path),
                            "finding_id": r.get("finding_id", ""),
                            "title": matched_pre.get("title", ""),
                            "message": matched_pre.get("message", ""),
                            "start_line": matched_pre.get("start_line", 1),
                            "diff": sanitize_campaign_text(str(r.get("diff", "")), cust_path, work_path),
                        }
                    )
        except Exception:
            pass

    if latest_report_path.is_file():
        try:
            post_rep = MigrationReport.from_dict(read_json_report(latest_report_path))
            if not safe_auto_fixes_applied and post_rep.fix_results:
                for r in post_rep.fix_results:
                    if r.get("status") == "applied":
                        safe_auto_fixes_applied.append(
                            {
                                "rule_id": r.get("rule_id", ""),
                                "file_path": sanitize_campaign_text(str(r.get("file_path", "")), cust_path, work_path),
                                "status": r.get("status", "applied"),
                                "reason": sanitize_campaign_text(str(r.get("reason", "")), cust_path, work_path),
                                "finding_id": r.get("finding_id", ""),
                                "title": "",
                                "message": "",
                                "start_line": 1,
                                "diff": sanitize_campaign_text(str(r.get("diff", "")), cust_path, work_path),
                            }
                        )
            for f in post_rep.findings:
                fd = f.to_dict()
                fd["file_path"] = sanitize_campaign_text(fd.get("file_path", ""), cust_path, work_path)
                fd["message"] = sanitize_campaign_text(fd.get("message", ""), cust_path, work_path)
                fd["suggestion"] = sanitize_campaign_text(fd.get("suggestion", ""), cust_path, work_path)
                static_findings.append(fd)
                if f.fix_policy is FixPolicy.MANUAL:
                    applied_int = interventions_by_fp.get(f.fingerprint)
                    manual_entry = dict(fd)
                    manual_entry["ai_intervention_applied"] = applied_int is not None
                    manual_entry["intervention_id"] = applied_int["intervention_id"] if applied_int else None
                    manual_findings_detected.append(manual_entry)
        except Exception:
            pass

    return static_findings, safe_auto_fixes_applied, manual_findings_detected


def build_campaign_final_report(state: CampaignState) -> dict[str, Any]:
    """Assemble complete persistent campaign report for JSON export, Markdown summary, and Dashboard."""
    c_dir = Path(state.config.campaign_dir).resolve()
    ws = WorkspaceManager(state.config)
    try:
        customer_verified = ws.verify_customer_integrity() == state.customer_snapshot_sha256
    except Exception:
        customer_verified = False

    cust_path = state.config.customer_addons_path
    work_path = str(state.config.working_addons_dir)
    project_identifier = Path(cust_path).name or state.config.campaign_id

    ledger = ManualInterventionLedger(ws)
    raw_interventions = [r.to_dict() for r in ledger.load_records()]
    interventions: list[dict[str, Any]] = []
    interventions_by_fp: dict[str, dict[str, Any]] = {}
    for item in raw_interventions:
        san_item = dict(item)
        san_item["relative_file"] = sanitize_campaign_text(str(item.get("relative_file", "")), cust_path, work_path)
        san_item["rationale"] = sanitize_campaign_text(str(item.get("rationale", "")), cust_path, work_path)
        san_item["diff"] = sanitize_campaign_text(str(item.get("diff", "")), cust_path, work_path)
        interventions.append(san_item)
        interventions_by_fp[str(item.get("finding_fingerprint", ""))] = san_item

    from_ver = state.config.env.from_version
    to_ver = state.config.env.to_version
    pair_coverage = get_migration_pair_coverage(from_ver, to_ver)
    branch_name = state.git_metadata.get("branch_name") or derive_campaign_branch_name(
        from_ver, to_ver, state.config.campaign_id
    )
    installed_count = sum(
        1 for st in state.module_statuses.values() if st == ModuleCampaignStatus.VERIFIED_INSTALLED.value
    )
    failed_count = sum(
        1 for st in state.module_statuses.values() if st == ModuleCampaignStatus.FAILED_INSTALL.value
    )
    total_count = len(state.module_statuses)
    last_iter = state.iterations[-1] if state.iterations else None

    # Build enriched module table combining roster, install status, and Stage 5 test validation
    roster_mods = state.roster.get("modules", {})
    per_mod_test = (
        last_iter.test_attempts[-1].get("per_module_results", {})
        if (last_iter and last_iter.test_attempts)
        else {}
    )
    modules_table: list[dict[str, Any]] = []
    for mod_name in sorted(state.module_statuses.keys()):
        rmod = roster_mods.get(mod_name, {})
        m_exec = per_mod_test.get(mod_name, {})
        modules_table.append(
            {
                "name": mod_name,
                "version": rmod.get("version", ""),
                "installable": bool(rmod.get("installable", True)),
                "application": bool(rmod.get("application", False)),
                "depends": list(rmod.get("depends", [])),
                "custom_depends": list(rmod.get("custom_depends", [])),
                "missing_depends": list(rmod.get("missing_depends", [])),
                "has_tests": bool(rmod.get("has_tests", False)),
                "test_files": list(rmod.get("test_files", [])),
                "install_status": state.module_statuses.get(mod_name, "pending"),
                "test_status": state.module_test_statuses.get(
                    mod_name, ModuleTestValidationStatus.TESTS_NOT_RUN.value
                ),
                "tests_run": int(m_exec.get("tests_run", 0)),
                "at_install_run": int(m_exec.get("at_install_run", 0)),
                "post_install_run": int(m_exec.get("post_install_run", 0)),
                "failures": int(m_exec.get("failures", 0)),
                "errors": int(m_exec.get("errors", 0)),
                "skipped": int(m_exec.get("skipped", 0)),
            }
        )

    # Enrich traceability links & split into (1) New Rules Created vs (2) Existing Rules Modified
    registry = get_starter_rule_registry()
    enriched_traceability: list[dict[str, Any]] = []
    new_rules_created: list[dict[str, Any]] = []
    existing_rules_modified: list[dict[str, Any]] = []
    for link in state.traceability_links:
        ld = link.to_dict()
        rdef = registry.get(link.rule_id)
        if rdef is not None:
            ld["rule_title"] = rdef.title
            ld["version_applicability"] = ld.get("version_applicability") or (
                f"{rdef.from_min}..{rdef.from_max} -> {rdef.to_min}..{rdef.to_max} "
                f"(packs: {', '.join(rdef.packs)})"
            )
            ld["positive_fixtures"] = list(rdef.positive_fixtures)
            ld["negative_fixtures"] = list(rdef.negative_fixtures)
        else:
            ld["rule_title"] = link.rule_id
            ld["version_applicability"] = ld.get("version_applicability") or f"{from_ver}->{to_ver}"
            ld["positive_fixtures"] = []
            ld["negative_fixtures"] = []
        enriched_traceability.append(ld)
        if ld.get("change_kind") == "modified_rule":
            existing_rules_modified.append(ld)
        else:
            new_rules_created.append(ld)

    static_findings, safe_auto_fixes_applied, manual_findings_detected = _load_static_and_safe_fix_data(
        c_dir=c_dir,
        cust_path=cust_path,
        work_path=work_path,
        interventions_by_fp=interventions_by_fp,
    )
    error_history = _reconstruct_error_history(state)

    # Evaluate current merge readiness
    stored_branch_audit = state.git_metadata.get("branch_audit")
    merge_evaluation = state.git_metadata.get("merge_evaluation") or evaluate_ready_for_merge(
        state=state,
        branch_audit=stored_branch_audit,
        tests_passed=bool(state.regression_suite_result.get("passed", False)),
    )

    return {
        "campaign_id": state.config.campaign_id,
        "project_identifier": project_identifier,
        "created_at": state.created_at,
        "updated_at": state.updated_at,
        "branch_name": branch_name,
        "head_commit": state.git_metadata.get("head_commit", ""),
        "pr_url": state.git_metadata.get("pr_url", ""),
        "ci_status": state.git_metadata.get("ci_status", ""),
        "status": str(state.status.value),
        "stopping_reason": sanitize_campaign_text(state.stopping_reason, cust_path, work_path),
        "installed_modules_count": installed_count,
        "failed_modules_count": failed_count,
        "total_modules_count": total_count,
        "migration": {
            "from_version": from_ver,
            "to_version": to_ver,
            "rule_coverage": pair_coverage,
        },
        "target_environment": {
            "community_path": sanitize_campaign_text(state.config.env.community_path, cust_path, work_path),
            "enterprise_path": sanitize_campaign_text(state.config.env.enterprise_path, cust_path, work_path),
            "odoo_bin": sanitize_campaign_text(state.config.env.odoo_bin, cust_path, work_path),
            "python_bin": sanitize_campaign_text(state.config.env.python_bin, cust_path, work_path),
        },
        "customer_addons_path": f"<CUSTOMER_ADDONS>/{project_identifier}",
        "working_addons_path": "<WORKING_ADDONS>",
        "customer_source_untouched": customer_verified,
        "customer_snapshot_sha256": state.customer_snapshot_sha256,
        "final_working_tree_sha256": state.working_tree_sha256,
        "iterations_completed": state.current_iteration,
        "roster": state.roster,
        "modules_table": modules_table,
        "module_statuses": dict(sorted(state.module_statuses.items())),
        "module_test_statuses": dict(sorted(state.module_test_statuses.items())),
        "module_test_summary": {
            "total_tests_run": last_iter.total_tests_run if last_iter else 0,
            "at_install_tests_run": last_iter.at_install_tests_run if last_iter else 0,
            "post_install_tests_run": last_iter.post_install_tests_run if last_iter else 0,
            "total_test_failures": last_iter.total_test_failures if last_iter else 0,
            "total_test_errors": last_iter.total_test_errors if last_iter else 0,
            "failed_test_modules": list(last_iter.failed_test_modules) if last_iter else [],
            "tests_not_run_modules": list(last_iter.tests_not_run_modules) if last_iter else [],
        },
        "error_history": error_history,
        "static_findings": static_findings,
        "new_rules_created": new_rules_created,
        "existing_rules_modified": existing_rules_modified,
        "safe_auto_fixes_applied": safe_auto_fixes_applied,
        "manual_findings_detected": manual_findings_detected,
        "controlled_manual_interventions": interventions,
        "preserved_manual_findings": [item["finding_snapshot"] for item in interventions],
        "traceability_links": enriched_traceability,
        "regression_suite_result": dict(state.regression_suite_result),
        "branch_audit": stored_branch_audit or {},
        "merge_evaluation": merge_evaluation,
        "next_recommended_action": state.next_recommended_action,
        "iterations": [it.to_dict() for it in state.iterations],
    }


def write_campaign_reports(state: CampaignState) -> tuple[Path, Path]:
    """Write `campaign_report.json` and `CAMPAIGN_SUMMARY.md` inside `campaign_dir`."""
    c_dir = Path(state.config.campaign_dir).resolve()
    data = build_campaign_final_report(state)

    json_path = c_dir / "campaign_report.json"
    atomic_write_text(json_path, json.dumps(data, indent=2, sort_keys=True) + "\n")

    tsum = data["module_test_summary"]
    ehist = data["error_history"]
    merge_eval = data["merge_evaluation"]

    md_lines = [
        f"# Migration Campaign Report — `{state.config.campaign_id}`",
        "",
        f"- **Project**: `{data['project_identifier']}`",
        f"- **Campaign Status**: `{state.status.value}`",
        f"- **Ready for Merge**: `{merge_eval.get('ready_for_merge_label', 'NO')}`",
        f"- **Campaign Branch**: `{data['branch_name']}` (`commit={data['head_commit'][:12] if data['head_commit'] else 'N/A'}`)",
        f"- **Migration Transition**: `Odoo {state.config.env.from_version} -> Odoo {state.config.env.to_version}` (`coverage={data['migration']['rule_coverage']}`)",
        f"- **Installed Modules**: `{data['installed_modules_count']} / {data['total_modules_count']}`",
        f"- **Odoo Module Tests Executed**: `{tsum['total_tests_run']}` (`at_install={tsum['at_install_tests_run']}`, `post_install={tsum['post_install_tests_run']}`, `failures={tsum['total_test_failures']}`, `errors={tsum['total_test_errors']}`)",
        f"- **Runtime/Test Issues**: `{ehist['unique_issues_count']} unique` (`{ehist['verified_resolved_issues_count']} verified resolved`, `{ehist['unresolved_issues_count']} unresolved`, `{ehist['total_occurrences_count']} total occurrences`)",
        f"- **SAFE_AUTO Fixes Applied**: `{len(data['safe_auto_fixes_applied'])}`",
        f"- **MANUAL Findings Detected**: `{len(data['manual_findings_detected'])}` (`{len(data['controlled_manual_interventions'])} AI working-copy interventions applied`)",
        f"- **Reason**: {data['stopping_reason'] or 'In progress'}",
        f"- **Original Customer Tree Untouched**: `{data['customer_source_untouched']}` (`{state.customer_snapshot_sha256[:12]}`)",
        f"- **Iterations Completed**: `{state.current_iteration}`",
        "",
        "## Per-Module Installation & Test Validation Status",
        "",
        "| Module | Installation Status | Test Validation Status | Discovered Test Files | Tests Run (`at`/`post`) | Failures / Errors |",
        "| :--- | :--- | :--- | :---: | :---: | :---: |",
    ]
    for mrow in data["modules_table"]:
        md_lines.append(
            f"| `{mrow['name']}` | `{mrow['install_status']}` | `{mrow['test_status']}` | "
            f"`{len(mrow['test_files'])}` | `{mrow['tests_run']} ({mrow['at_install_run']}/{mrow['post_install_run']})` | "
            f"`{mrow['failures']} / {mrow['errors']}` |"
        )

    md_lines.extend(["", "## Incident-to-Rule Traceability (`New` vs `Modified` Rules)", ""])
    if data["traceability_links"]:
        md_lines.extend(
            [
                "| Change Kind | Module | Incident ID | Rule ID | Version Applicability | Policy | Fresh Copy Verified | Installation Outcome |",
                "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for link in data["traceability_links"]:
            md_lines.append(
                f"| `{link.get('change_kind', 'new_rule')}` | `{link['module']}` | `{link['incident_id']}` | "
                f"`{link['rule_id']}` | `{link.get('version_applicability', '')}` | `{link['fix_policy']}` | "
                f"`{link['verified_on_fresh_copy']}` | `{link.get('installation_outcome', '')}` |"
            )
    else:
        md_lines.append("_No new or modified rules recorded in this campaign._")

    md_lines.extend(["", "## Controlled Working-Copy Manual Interventions (`FixPolicy.MANUAL`)", ""])
    if data["controlled_manual_interventions"]:
        for item in data["controlled_manual_interventions"]:
            md_lines.extend(
                [
                    f"### `{item['intervention_id']}` — `{item['rule_id']}` (`{item['relative_file']}`)",
                    f"- **Finding Fingerprint**: `{item['finding_fingerprint']}`",
                    f"- **Rationale**: {item['rationale']}",
                    "```diff",
                    item["diff"].rstrip(),
                    "```",
                    "",
                ]
            )
    else:
        md_lines.append("_No manual working-copy interventions applied._")

    md_path = c_dir / "CAMPAIGN_SUMMARY.md"
    atomic_write_text(md_path, "\n".join(md_lines) + "\n")
    return json_path, md_path
