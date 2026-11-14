"""Fresh-copy Migrator improvement verifier.

When the AI agent adds or improves a generic rule/scanner/fixer in the Migrator:
1. Resets `working_addons/` cleanly from immutable `baseline_addons/`.
2. Runs the canonical Migrator `scan` operation on the fresh working copy.
3. Verifies that the new/updated `rule_id` is now emitted on the fresh working copy.
4. Runs `fix --safe` via the Migrator's `FixEngine` (so only `FixEngine` applies `SAFE_AUTO` edits).
5. If the rule is `SAFE_AUTO`, verifies `FixEngine` applied the patch and cleared the finding.
6. Replays any recorded manual interventions from `ManualInterventionLedger`.
7. Verifies original customer project integrity remains 100% untouched.
"""

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

from odoo_migrator.domain.enums import FixPolicy
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.fixers.atomic import atomic_write_text
from odoo_migrator.operations import execute
from odoo_migrator.reporting.json_report import write_json_report
from odoo_migrator.rules.starter_rules import get_starter_rule_registry

from .interventions import ManualInterventionLedger
from .workspace import WorkspaceManager


@dataclass
class ImprovementVerificationResult:
    """Outcome of verifying a new/updated rule on a fresh working copy."""

    rule_id: str
    incident_id: str
    detected_on_fresh_copy: bool
    matched_findings_count: int
    fix_policy: str
    safe_auto_applied_count: int = 0
    cleared_after_safe_fix: bool = False
    replayed_manual_interventions: list[str] = field(default_factory=list)
    working_tree_sha256: str = ""
    passed: bool = False
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "incident_id": self.incident_id,
            "detected_on_fresh_copy": self.detected_on_fresh_copy,
            "matched_findings_count": self.matched_findings_count,
            "fix_policy": self.fix_policy,
            "safe_auto_applied_count": self.safe_auto_applied_count,
            "cleared_after_safe_fix": self.cleared_after_safe_fix,
            "replayed_manual_interventions": list(self.replayed_manual_interventions),
            "working_tree_sha256": self.working_tree_sha256,
            "passed": self.passed,
            "message": self.message,
        }


def run_fresh_working_copy_scan_and_safe_fix(
    workspace: WorkspaceManager,
    ledger: ManualInterventionLedger,
) -> tuple[MigrationReport, dict[str, Any], MigrationReport, list[str]]:
    """
    Reset `working_addons/` from `baseline_addons/`, run canonical `scan` + `fix --safe`,
    rescan after `SAFE_AUTO` fixes, and replay recorded `MANUAL` interventions.
    """
    workspace.verify_customer_integrity()
    workspace.reset_working_copy_from_baseline()

    cfg_path = str(workspace.config.migrator_config_path)
    cache_path = str(workspace.config.index_cache_path)

    # 1. Scan fresh baseline copy
    scan_res = execute(
        "scan",
        {
            "config": cfg_path,
            "cache_path": cache_path,
            "output_file": str(workspace.campaign_dir / "fresh_pre_fix_report.json"),
        },
    )
    pre_report = MigrationReport.from_dict(scan_res["report"])

    # 2. Apply approved SAFE_AUTO fixes exclusively via FixEngine
    fix_res = execute(
        "fix",
        {
            "config": cfg_path,
            "cache_path": cache_path,
            "safe": True,
            "allow_dirty": False,
        },
    )
    workspace.commit_working_copy("Apply Migrator SAFE_AUTO fixes")

    working_root = workspace.working_dir.resolve()
    file_diff_map: dict[str, str] = {}
    sanitized_diffs: list[dict[str, Any]] = []
    for d in fix_res.get("diffs", []):
        raw_fp = str(d.get("file_path", ""))
        p_obj = Path(raw_fp)
        rel_fp = (
            p_obj.resolve().relative_to(working_root).as_posix()
            if p_obj.is_absolute() and p_obj.resolve().is_relative_to(working_root)
            else raw_fp
        )
        raw_diff = str(d.get("diff", "")).replace(str(working_root) + "/", "")
        file_diff_map[rel_fp] = raw_diff
        sanitized_diffs.append(
            {
                "file_path": rel_fp,
                "original_digest": d.get("original_digest", ""),
                "diff": raw_diff,
            }
        )

    sanitized_results: list[dict[str, Any]] = []
    for r in fix_res.get("results", []):
        raw_fp = str(r.get("file_path", ""))
        p_obj = Path(raw_fp)
        rel_fp = (
            p_obj.resolve().relative_to(working_root).as_posix()
            if p_obj.is_absolute() and p_obj.resolve().is_relative_to(working_root)
            else raw_fp
        )
        raw_diff = str(r.get("diff") or file_diff_map.get(rel_fp, "")).replace(str(working_root) + "/", "")
        item_copy = dict(r)
        item_copy["file_path"] = rel_fp
        item_copy["diff"] = raw_diff
        sanitized_results.append(item_copy)

    safe_fixes_payload = {
        "accounting": fix_res.get("accounting", {}),
        "results": sanitized_results,
        "diffs": sanitized_diffs,
    }
    atomic_write_text(
        workspace.campaign_dir / "latest_safe_fixes.json",
        json.dumps(safe_fixes_payload, indent=2, sort_keys=True) + "\n",
    )

    # 3. Rescan after SAFE_AUTO fixes (before manual interventions) so remaining MANUAL findings are captured
    post_scan_res = execute(
        "scan",
        {
            "config": cfg_path,
            "cache_path": cache_path,
            "output_file": str(workspace.campaign_dir / "latest_static_report.json"),
        },
    )
    post_report = MigrationReport.from_dict(post_scan_res["report"])
    post_report.fix_results = sanitized_results
    write_json_report(post_report, workspace.campaign_dir / "latest_static_report.json")

    # 4. Replay logged manual interventions for test continuation
    replayed = ledger.replay_interventions()
    workspace.verify_customer_integrity()

    return pre_report, fix_res, post_report, replayed


def verify_migrator_improvement(
    workspace: WorkspaceManager,
    ledger: ManualInterventionLedger,
    rule_id: str,
    incident_id: str = "",
) -> ImprovementVerificationResult:
    """Verify on a fresh working copy that `rule_id` detects (and if SAFE_AUTO, fixes) the target issue."""
    registry = get_starter_rule_registry()
    rule_def = registry.get(rule_id)
    if rule_def is None:
        return ImprovementVerificationResult(
            rule_id=rule_id,
            incident_id=incident_id,
            detected_on_fresh_copy=False,
            matched_findings_count=0,
            fix_policy="unknown",
            passed=False,
            message=f"Rule '{rule_id}' does not exist in production RuleRegistry.",
        )

    pre_report, fix_res, post_report, replayed = run_fresh_working_copy_scan_and_safe_fix(workspace, ledger)
    pre_matches = [f for f in pre_report.findings if f.rule_id == rule_id]
    detected = len(pre_matches) > 0

    applied_for_rule = sum(
        1
        for r in fix_res.get("results", [])
        if r.get("rule_id") == rule_id and r.get("status") == "applied"
    )
    post_matches = [f for f in post_report.findings if f.rule_id == rule_id]
    cleared = detected and len(post_matches) == 0

    if not detected:
        passed = False
        msg = f"Rule '{rule_id}' was NOT detected on the fresh working copy."
    elif rule_def.fix_policy is FixPolicy.SAFE_AUTO:
        passed = applied_for_rule > 0 and cleared
        msg = (
            f"Rule '{rule_id}' detected ({len(pre_matches)}) and SAFE_AUTO fixed ({applied_for_rule} applied)."
            if passed
            else f"Rule '{rule_id}' is SAFE_AUTO but failed to apply/clear (applied={applied_for_rule}, remaining={len(post_matches)})."
        )
    else:
        passed = True
        msg = (
            f"Rule '{rule_id}' detected ({len(pre_matches)}) as MANUAL on fresh working copy; "
            "ready for controlled manual intervention or human review."
        )

    return ImprovementVerificationResult(
        rule_id=rule_id,
        incident_id=incident_id,
        detected_on_fresh_copy=detected,
        matched_findings_count=len(pre_matches),
        fix_policy=str(rule_def.fix_policy.value),
        safe_auto_applied_count=applied_for_rule,
        cleared_after_safe_fix=cleared,
        replayed_manual_interventions=replayed,
        working_tree_sha256=workspace.compute_working_tree_digest(),
        passed=passed,
        message=msg,
    )
