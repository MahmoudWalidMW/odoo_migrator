"""Final campaign report generator (JSON + Markdown summary)."""

import json
from pathlib import Path
from typing import Any

from odoo_migrator.fixers.atomic import atomic_write_text
from odoo_migrator.rules.packs import get_migration_pair_coverage

from .git_isolation import derive_campaign_branch_name
from .governor import CampaignState, ModuleCampaignStatus
from .interventions import ManualInterventionLedger
from .workspace import WorkspaceManager


def build_campaign_final_report(state: CampaignState) -> dict[str, Any]:
    """Assemble final per-module status, traceability, and preserved manual findings."""
    ws = WorkspaceManager(state.config)
    customer_verified = ws.verify_customer_integrity() == state.customer_snapshot_sha256
    ledger = ManualInterventionLedger(ws)
    interventions = [r.to_dict() for r in ledger.load_records()]

    from_ver = state.config.env.from_version
    to_ver = state.config.env.to_version
    pair_coverage = get_migration_pair_coverage(from_ver, to_ver)
    branch_name = derive_campaign_branch_name(from_ver, to_ver, state.config.campaign_id)
    installed_count = sum(
        1 for st in state.module_statuses.values() if st == ModuleCampaignStatus.VERIFIED_INSTALLED.value
    )
    total_count = len(state.module_statuses)

    return {
        "campaign_id": state.config.campaign_id,
        "branch_name": branch_name,
        "status": str(state.status.value),
        "stopping_reason": state.stopping_reason,
        "installed_modules_count": installed_count,
        "total_modules_count": total_count,
        "migration": {
            "from_version": from_ver,
            "to_version": to_ver,
            "rule_coverage": pair_coverage,
        },
        "target_environment": {
            "community_path": state.config.env.community_path,
            "enterprise_path": state.config.env.enterprise_path,
            "odoo_bin": state.config.env.odoo_bin,
            "python_bin": state.config.env.python_bin,
        },
        "customer_addons_path": state.config.customer_addons_path,
        "working_addons_path": str(state.config.working_addons_dir),
        "customer_source_untouched": customer_verified,
        "customer_snapshot_sha256": state.customer_snapshot_sha256,
        "final_working_tree_sha256": state.working_tree_sha256,
        "iterations_completed": state.current_iteration,
        "module_statuses": dict(sorted(state.module_statuses.items())),
        "traceability_links": [t.to_dict() for t in state.traceability_links],
        "controlled_manual_interventions": interventions,
        "preserved_manual_findings": [item["finding_snapshot"] for item in interventions],
        "iterations": [it.to_dict() for it in state.iterations],
    }


def write_campaign_reports(state: CampaignState) -> tuple[Path, Path]:
    """Write `campaign_report.json` and `CAMPAIGN_SUMMARY.md` inside `campaign_dir`."""
    c_dir = Path(state.config.campaign_dir).resolve()
    data = build_campaign_final_report(state)

    json_path = c_dir / "campaign_report.json"
    atomic_write_text(json_path, json.dumps(data, indent=2, sort_keys=True) + "\n")

    md_lines = [
        f"# Migration Campaign Report — `{state.config.campaign_id}`",
        "",
        f"- **Campaign Status**: `{state.status.value}`",
        f"- **Campaign Branch**: `{data['branch_name']}`",
        f"- **Migration Transition**: `Odoo {state.config.env.from_version} -> Odoo {state.config.env.to_version}` (`coverage={data['migration']['rule_coverage']}`)",
        f"- **Installed Modules**: `{data['installed_modules_count']} / {data['total_modules_count']}`",
        f"- **Reason**: {state.stopping_reason or 'In progress'}",
        f"- **Original Customer Path**: `{state.config.customer_addons_path}`",
        f"- **Original Customer Tree Untouched**: `{data['customer_source_untouched']}` (`{state.customer_snapshot_sha256[:12]}`)",
        f"- **Isolated Working Copy**: `{state.config.working_addons_dir}` (`{state.working_tree_sha256[:12]}`)",
        f"- **Iterations Completed**: `{state.current_iteration}`",
        "",
        "## Per-Module Status",
        "",
        "| Module | Status |",
        "| :--- | :--- |",
    ]
    for mod, st in sorted(state.module_statuses.items()):
        md_lines.append(f"| `{mod}` | `{st}` |")

    md_lines.extend(["", "## Incident-to-Rule Traceability", ""])
    if state.traceability_links:
        md_lines.extend(
            [
                "| Module | Incident ID | Rule ID | Policy | Verified on Fresh Copy |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for link in state.traceability_links:
            md_lines.append(
                f"| `{link.module}` | `{link.incident_id}` | `{link.rule_id}` | "
                f"`{link.fix_policy}` | `{link.verified_on_fresh_copy}` |"
            )
    else:
        md_lines.append("_No new incident-to-rule promotions recorded in this campaign._")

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
