"""Unit tests for TASK-C4: Fresh-Copy Improvement Verifier & Controlled Manual Intervention Ledger."""

from pathlib import Path
import pytest

from odoo_migrator.campaign.config import CampaignConfig, CampaignEnvironmentConfig
from odoo_migrator.campaign.interventions import ManualInterventionLedger
from odoo_migrator.campaign.verifier import verify_migrator_improvement
from odoo_migrator.campaign.workspace import WorkspaceManager
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport


def _setup_campaign_with_addons(tmp_path: Path) -> tuple[WorkspaceManager, ManualInterventionLedger]:
    customer = tmp_path / "customer_addons"
    mod = customer / "sample_sale"
    views = mod / "views"
    views.mkdir(parents=True)
    (mod / "__init__.py").write_text("\n", encoding="utf-8")
    (mod / "__manifest__.py").write_text(
        "{\n"
        "    'name': 'Sample Sale',\n"
        "    'version': '16.0.1.0.0',\n"
        "    'depends': ['base'],\n"
        "    'data': ['views/sale_views.xml'],\n"
        "}\n",
        encoding="utf-8",
    )
    (views / "sale_views.xml").write_text(
        "<odoo>\n"
        "    <record id=\"view_sample_tree\" model=\"ir.ui.view\">\n"
        "        <field name=\"name\">sample.tree</field>\n"
        "        <field name=\"model\">res.partner</field>\n"
        "        <field name=\"arch\" type=\"xml\">\n"
        "            <tree string=\"Partners\">\n"
        "                <field name=\"name\"/>\n"
        "            </tree>\n"
        "        </field>\n"
        "    </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )

    cfg = CampaignConfig(
        campaign_id="testc004",
        customer_addons_path=str(customer),
        campaign_dir=str(tmp_path / "campaigns" / "testc004"),
        env=CampaignEnvironmentConfig(),
    )
    ws = WorkspaceManager(cfg)
    ws.initialize()
    ledger = ManualInterventionLedger(ws)
    return ws, ledger


def test_manual_intervention_ledger_enforces_manual_policy_and_replays(tmp_path: Path) -> None:
    ws, ledger = _setup_campaign_with_addons(tmp_path)

    safe_finding = Finding.create(
        id="f-safe",
        rule_id="XML18-VIEW-TREE-LIST-001",
        file_path="sample_sale/views/sale_views.xml",
        start_line=6,
        end_line=8,
        structural_locator="view_sample_tree:tree",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="<tree> to <list>",
        message="Use <list>",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )
    manual_finding = Finding.create(
        id="f-man",
        rule_id="JS17-LEGACY-DEFINE-001",
        file_path="sample_sale/views/sale_views.xml",
        start_line=7,
        end_line=7,
        structural_locator="view_sample_tree:field:name",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        scope=Scope.RUNTIME,
        title="Manual review item",
        message="Requires manual adjustment",
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.SEMANTIC,
    )
    report = MigrationReport(findings=[safe_finding, manual_finding])

    # 1. Rejects SAFE_AUTO finding
    with pytest.raises(PermissionError, match="FixPolicy.MANUAL"):
        ledger.apply_and_record(
            report,
            finding_fingerprint=safe_finding.fingerprint,
            rationale="Try manual override on SAFE_AUTO",
            target_snippet='<tree string="Partners">',
            replacement_snippet='<list string="Partners">',
        )

    # 2. Rejects empty rationale
    with pytest.raises(ValueError, match="rationale"):
        ledger.apply_and_record(
            report,
            finding_fingerprint=manual_finding.fingerprint,
            rationale="   ",
            target_snippet='<field name="name"/>',
            replacement_snippet='<field name="display_name"/>',
        )

    # 3. Applies and records valid MANUAL intervention on working copy only
    rec = ledger.apply_and_record(
        report,
        finding_fingerprint=manual_finding.fingerprint,
        rationale="Replace legacy field with display_name in isolated working copy to continue install test",
        target_snippet='<field name="name"/>',
        replacement_snippet='<field name="display_name"/>',
    )
    assert rec.rule_id == "JS17-LEGACY-DEFINE-001"
    assert rec.finding_snapshot["fingerprint"] == manual_finding.fingerprint
    working_xml = (ws.working_dir / "sample_sale/views/sale_views.xml").read_text(encoding="utf-8")
    assert '<field name="display_name"/>' in working_xml

    # Customer original file is untouched
    customer_xml = (ws.customer_path / "sample_sale/views/sale_views.xml").read_text(encoding="utf-8")
    assert '<field name="name"/>' in customer_xml
    assert '<field name="display_name"/>' not in customer_xml


def test_verify_migrator_improvement_resets_runs_fix_engine_and_replays_manual(tmp_path: Path) -> None:
    ws, ledger = _setup_campaign_with_addons(tmp_path)

    # Record a manual intervention first
    manual_finding = Finding.create(
        id="f-man",
        rule_id="JS17-LEGACY-DEFINE-001",
        file_path="sample_sale/views/sale_views.xml",
        start_line=7,
        end_line=7,
        structural_locator="view_sample_tree:field:name",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        scope=Scope.RUNTIME,
        title="Manual review item",
        message="Requires manual adjustment",
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.SEMANTIC,
    )
    ledger.apply_and_record(
        MigrationReport(findings=[manual_finding]),
        finding_fingerprint=manual_finding.fingerprint,
        rationale="Use display_name for test continuation",
        target_snippet='<field name="name"/>',
        replacement_snippet='<field name="display_name"/>',
    )

    # Verify XML18-VIEW-TREE-LIST-001 on a fresh working copy reset
    res = verify_migrator_improvement(
        ws,
        ledger,
        rule_id="XML18-VIEW-TREE-LIST-001",
        incident_id="inc_001_tree_to_list",
    )
    assert res.passed is True
    assert res.detected_on_fresh_copy is True
    assert res.safe_auto_applied_count == 1
    assert res.cleared_after_safe_fix is True
    assert len(res.replayed_manual_interventions) == 1

    # Working copy now has BOTH the FixEngine SAFE_AUTO `<list>` edit AND the replayed manual edit
    final_xml = (ws.working_dir / "sample_sale/views/sale_views.xml").read_text(encoding="utf-8")
    assert '<list string="Partners">' in final_xml
    assert '<field name="display_name"/>' in final_xml
    ws.verify_customer_integrity()
