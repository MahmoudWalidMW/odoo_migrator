"""Unit tests for the Development-Only Campaign Dashboard, persistent campaign history
reconstruction, and strict commercial product exclusion."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from devtools.campaign.cli import main as campaign_main
from devtools.campaign.config import CampaignEnvironmentConfig
from devtools.campaign.dashboard import create_campaign_dashboard_app
from devtools.campaign.governor import CampaignGovernor, CampaignStatus, TraceabilityLink
from devtools.campaign.reporting import build_campaign_final_report
from odoo_migrator.cli import create_parser as create_commercial_parser, main as commercial_main
from odoo_migrator.web.app import create_app as create_commercial_web_app


def _create_fake_versions_root(base: Path) -> Path:
    root = base / "odoo_versions"
    for ver in (16, 17, 18, 19):
        v_dir = root / f"v{ver}"
        comm = v_dir / f"odoo{ver}" / "addons" / "base"
        comm.mkdir(parents=True, exist_ok=True)
        (comm / "__manifest__.py").write_text(
            f'{{"name": "Base {ver}", "version": "{ver}.0.1.0"}}',
            encoding="utf-8",
        )
        ent = v_dir / f"enterprise-{ver}.0" / "web_enterprise"
        ent.mkdir(parents=True, exist_ok=True)
        (ent / "__manifest__.py").write_text(
            f'{{"name": "Enterprise {ver}", "version": "{ver}.0.1.0"}}',
            encoding="utf-8",
        )
        obin = v_dir / f"odoo{ver}" / "odoo-bin"
        obin.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        pybin = v_dir / f"venv{ver}" / "bin" / "python"
        pybin.parent.mkdir(parents=True, exist_ok=True)
        pybin.write_text("#!/bin/sh\n", encoding="utf-8")
        conf_dir = v_dir / "conf"
        conf_dir.mkdir(parents=True, exist_ok=True)
        (conf_dir / f"v{ver}.conf").write_text(
            "[options]\ndb_host = localhost\ndb_port = 5432\ndb_user = admin\ndb_password = secret_db_pwd_99\n",
            encoding="utf-8",
        )
    return root


def _create_sample_customer_addon(base: Path) -> Path:
    addons_dir = base / "customer_addons"
    mod_dir = addons_dir / "customer_sale"
    (mod_dir / "models").mkdir(parents=True, exist_ok=True)
    (mod_dir / "views").mkdir(parents=True, exist_ok=True)
    (mod_dir / "tests").mkdir(parents=True, exist_ok=True)
    (mod_dir / "__manifest__.py").write_text(
        '{\n'
        '    "name": "Customer Sale",\n'
        '    "version": "16.0.1.0.0",\n'
        '    "depends": ["base"],\n'
        '    "data": ["views/customer_sale_views.xml"],\n'
        '    "installable": True,\n'
        '}\n',
        encoding="utf-8",
    )
    (mod_dir / "__init__.py").write_text("from . import models\n", encoding="utf-8")
    (mod_dir / "models" / "__init__.py").write_text("from . import sale\n", encoding="utf-8")
    # Include select=True (SAFE_AUTO fixable) + unknown comodel reference (MANUAL finding)
    (mod_dir / "models" / "sale.py").write_text(
        "from odoo import fields, models\n\n\n"
        "class CustomerSale(models.Model):\n"
        "    _name = 'customer.sale'\n"
        "    _description = 'Customer Sale'\n"
        "    name = fields.Char(string='Name', select=True)\n"
        "    custom_ref_id = fields.Many2one('nonexistent.custom.model', string='Custom Ref')\n",
        encoding="utf-8",
    )
    (mod_dir / "views" / "customer_sale_views.xml").write_text(
        "<odoo>\n"
        '  <record id="view_customer_sale_tree" model="ir.ui.view">\n'
        '    <field name="name">customer.sale.tree</field>\n'
        '    <field name="model">customer.sale</field>\n'
        '    <field name="arch" type="xml">\n'
        '      <tree string="Sales">\n'
        '        <field name="name"/>\n'
        "      </tree>\n"
        "    </field>\n"
        "  </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )
    (mod_dir / "tests" / "__init__.py").write_text("from . import test_sale\n", encoding="utf-8")
    (mod_dir / "tests" / "test_sale.py").write_text(
        "from odoo.tests import TransactionCase\n\n\n"
        "class TestCustomerSale(TransactionCase):\n"
        "    def test_create_sale(self):\n"
        "        rec = self.env['customer.sale'].create({'name': 'SO001'})\n"
        "        self.assertEqual(rec.name, 'SO001')\n",
        encoding="utf-8",
    )
    return addons_dir


def test_persistent_campaign_history_five_categories_and_verified_resolution(tmp_path: Path) -> None:
    """Verify persistent campaign reconstruction distinguishes:
    1. new_rules_created vs existing_rules_modified
    2. safe_auto_fixes_applied (with diffs)
    3. manual_findings_detected vs controlled_manual_interventions (with diffs)
    4. unique_issues vs repeated occurrences
    5. resolution_status == 'verified_resolved' ONLY after subsequent verification.
    """
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_sample_customer_addon(tmp_path)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root).for_transition(16, 19)
    campaigns_root = tmp_path / ".odoo-migrator" / "campaigns"

    gov = CampaignGovernor.init_campaign(
        customer_addons_path=addons_dir,
        env_cfg=env_cfg,
        campaigns_root=campaigns_root,
        campaign_id="campda01",
    )

    # Run initial scan and SAFE_AUTO fix (captures latest_safe_fixes.json with diffs)
    scan_res = gov.run_scan_and_safe_fix()
    assert scan_res["fix_accounting"]["patches_applied"] >= 1

    # Iteration 1: fails during runtime install due to uom.category / view error
    def fake_create_db(self, db_name: str) -> str:
        return db_name

    def fake_drop_db(self, db_name: str) -> bool:
        return True

    iter_counter = {"calls": 0}

    working_model_path = gov.campaign_dir / "working_addons" / "customer_sale" / "models" / "sale.py"

    def fake_runner_iter1(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        iter_counter["calls"] += 1
        log_path.write_text(
            f"2026-11-14 11:59:59,000 1 INFO db odoo.modules.loading: Loading module customer_sale (1/1)\n"
            f"2026-11-14 12:00:00,000 1 ERROR db odoo.modules.registry: Failed to load registry\n"
            f"Traceback (most recent call last):\n"
            f'  File "{working_model_path}", line 8, in <module>\n'
            f"    uom_categ_id = fields.Many2one('uom.category', string='UoM Category')\n"
            f"AttributeError: 'customer.sale' object has no attribute 'uom_categ_id'\n",
            encoding="utf-8",
        )
        return 1, False

    with (
        patch("devtools.campaign.db_manager.DisposableDbManager.create_disposable_db", autospec=True, side_effect=fake_create_db),
        patch("devtools.campaign.db_manager.DisposableDbManager.drop_disposable_db", autospec=True, side_effect=fake_drop_db),
        patch(
            "devtools.campaign.db_manager.DisposableDbManager.query_module_states",
            return_value={"customer_sale": "to install"},
        ),
        patch("devtools.campaign.odoo_harness._default_odoo_process_runner", side_effect=fake_runner_iter1),
    ):
        gov.run_install_iteration()

    state = gov.load_state()
    assert state.status is CampaignStatus.AWAITING_AGENT_ACTION

    # Verify interrupted state is reconstructible for the dashboard before resume
    mid_report = build_campaign_final_report(state)
    assert mid_report["status"] == "awaiting_agent_action"
    assert mid_report["error_history"]["unique_issues_count"] >= 1
    assert mid_report["error_history"]["verified_resolved_issues_count"] == 0
    assert mid_report["error_history"]["unresolved_issues_count"] == mid_report["error_history"]["unique_issues_count"]
    # Must NOT be marked verified_resolved before a subsequent iteration verifies it!
    for issue in mid_report["error_history"]["unique_issues"]:
        assert issue["resolution_status"] == "unresolved"
        assert issue["verified_in_iteration"] is None
        assert str(addons_dir) not in issue["message"]
        assert str(addons_dir) not in issue["sanitized_traceback"]

    # Record 1 newly created rule and 1 modified existing rule in traceability_links
    state = gov.load_state()
    state.traceability_links.append(
        TraceabilityLink(
            failure_signature="customer_sale|KeyError|uom.category",
            module="customer_sale",
            incident_id="INC-901",
            rule_id="XML-NEW-901",
            fix_policy="safe_auto",
            verified_on_fresh_copy=True,
            verified_at="2026-11-15T00:10:00+00:00",
            change_kind="new_rule",
            regression_tests=["tests/unit/test_xml_new_901.py"],
            version_applicability="16..18 -> 19..19",
            installation_outcome="pending_next_install_iteration",
        )
    )
    state.traceability_links.append(
        TraceabilityLink(
            failure_signature="customer_sale|ValueError|select_true",
            module="customer_sale",
            incident_id="INC-902",
            rule_id="PY-API-001",
            fix_policy="safe_auto",
            verified_on_fresh_copy=True,
            verified_at="2026-11-15T00:11:00+00:00",
            change_kind="modified_rule",
            regression_tests=["tests/unit/test_py_api_001.py"],
            version_applicability="16..18 -> 17..19",
            installation_outcome="pending_next_install_iteration",
        )
    )
    gov.save_state(state)

    # Find the MANUAL finding fingerprint for uom.category from latest_static_report.json
    static_rep = json.loads((gov.campaign_dir / "latest_static_report.json").read_text(encoding="utf-8"))
    manual_findings = [f for f in static_rep["findings"] if f["fix_policy"] == "manual"]
    assert len(manual_findings) >= 1
    manual_fp = manual_findings[0]["fingerprint"]

    # Apply a controlled MANUAL intervention to the isolated working copy
    gov.apply_manual_intervention(
        finding_fingerprint=manual_fp,
        rationale="Replaced unknown comodel reference in working copy.",
        target_snippet="    custom_ref_id = fields.Many2one('nonexistent.custom.model', string='Custom Ref')\n",
        replacement_snippet="    # Removed unknown comodel reference after manual review\n",
    )

    # Iteration 2: Installation succeeds AND Stage 5 module tests succeed
    def fake_runner_iter2(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        if "--test-enable" not in cmd:
            log_path.write_text(
                "2026-11-14 12:05:00,000 1 INFO db odoo.modules.loading: Modules loaded.\n",
                encoding="utf-8",
            )
        else:
            log_path.write_text(
                "2026-11-14 12:05:01,000 1 INFO db odoo.addons.customer_sale.tests.test_sale: "
                "Starting TestCustomerSale.test_create_sale ...\n"
                "2026-11-14 12:05:02,000 1 INFO db odoo.tests.stats: customer_sale: 1 tests 0.05s 5 queries\n"
                "2026-11-14 12:05:02,100 1 INFO db odoo.tests.result: 0 failed, 0 error(s) of 1 tests\n",
                encoding="utf-8",
            )
        return 0, False

    with (
        patch("devtools.campaign.db_manager.DisposableDbManager.create_disposable_db", autospec=True, side_effect=fake_create_db),
        patch("devtools.campaign.db_manager.DisposableDbManager.drop_disposable_db", autospec=True, side_effect=fake_drop_db),
        patch(
            "devtools.campaign.db_manager.DisposableDbManager.query_module_states",
            return_value={"customer_sale": "installed"},
        ),
        patch("devtools.campaign.odoo_harness._default_odoo_process_runner", side_effect=fake_runner_iter2),
    ):
        gov.run_install_iteration()

    state = gov.load_state()
    assert state.status is CampaignStatus.COMPLETED_SUCCESS

    # Record regression suite and git metadata
    gov.record_regression_suite_result(
        passed=True,
        command="pytest -q",
        summary="415 passed in 11.2s",
    )
    gov.record_git_metadata(
        branch_name="campaign/16-to-19/campda01",
        head_commit="a1b2c3d4e5f6",
        base_ref="main",
        pr_url="https://github.com/example/odoo_migrator/pull/42",
        ci_status="passed",
    )

    # Reconstruct final report from disk directory (simulating process restart)
    reloaded_gov = CampaignGovernor(gov.campaign_dir)
    final_report = build_campaign_final_report(reloaded_gov.load_state())

    # 1. Verify 5 distinct categories
    assert len(final_report["new_rules_created"]) == 1
    assert final_report["new_rules_created"][0]["rule_id"] == "XML-NEW-901"
    assert final_report["new_rules_created"][0]["change_kind"] == "new_rule"
    assert final_report["new_rules_created"][0]["installation_outcome"] == "verified_installed_and_tests_passed_iter_2"

    assert len(final_report["existing_rules_modified"]) == 1
    assert final_report["existing_rules_modified"][0]["rule_id"] == "PY-API-001"
    assert final_report["existing_rules_modified"][0]["change_kind"] == "modified_rule"

    assert len(final_report["safe_auto_fixes_applied"]) >= 1
    assert any(fx.get("diff") for fx in final_report["safe_auto_fixes_applied"])

    assert len(final_report["manual_findings_detected"]) >= 1
    assert len(final_report["controlled_manual_interventions"]) == 1
    intervention = final_report["controlled_manual_interventions"][0]
    assert intervention["relative_file"] == "customer_sale/models/sale.py"
    assert "-    custom_ref_id = fields.Many2one" in intervention["diff"]
    assert "+    # Removed unknown comodel reference" in intervention["diff"]

    # 2. Verify error resolution status is now 'verified_resolved' with evidence from iteration 2
    assert final_report["error_history"]["unique_issues_count"] >= 1
    assert (
        final_report["error_history"]["verified_resolved_issues_count"]
        == final_report["error_history"]["unique_issues_count"]
    )
    resolved_issue = final_report["error_history"]["unique_issues"][0]
    assert resolved_issue["resolution_status"] == "verified_resolved"
    assert resolved_issue["verified_in_iteration"] == 2

    # 3. Verify original customer project was untouched
    orig_model = addons_dir / "customer_sale" / "models" / "sale.py"
    assert "select=True" in orig_model.read_text(encoding="utf-8")
    assert "nonexistent.custom.model" in orig_model.read_text(encoding="utf-8")


def test_dashboard_api_endpoints_filtering_and_security_guards(tmp_path: Path) -> None:
    """Verify read-only local dashboard endpoints, query filters, localhost check, and path traversal guard."""
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_sample_customer_addon(tmp_path)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root).for_transition(16, 19)
    campaigns_root = tmp_path / ".odoo-migrator" / "campaigns"

    gov = CampaignGovernor.init_campaign(
        customer_addons_path=addons_dir,
        env_cfg=env_cfg,
        campaigns_root=campaigns_root,
        campaign_id="campui01",
    )
    gov.run_scan_and_safe_fix()
    gov.record_git_metadata(
        branch_name="campaign/16-to-19/campui01",
        head_commit="deadbeef1234",
        ci_status="passed",
    )

    app = create_campaign_dashboard_app(campaigns_root=campaigns_root)
    client = TestClient(app, base_url="http://127.0.0.1:8766")

    # 1. GET / serves HTML UI
    res_html = client.get("/")
    assert res_html.status_code == 200
    assert "INTERNAL DEVTOOLS • READ-ONLY" in res_html.text
    assert "Odoo Migrator" in res_html.text

    # 2. GET /api/dev/campaigns returns overview list and supports filters
    res_list = client.get("/api/dev/campaigns")
    assert res_list.status_code == 200
    payload = res_list.json()
    assert payload["total"] == 1
    assert payload["campaigns"][0]["campaign_id"] == "campui01"
    assert payload["campaigns"][0]["branch_name"] == "campaign/16-to-19/campui01"

    # Filter by matching version and non-matching version
    assert client.get("/api/dev/campaigns?to_version=19").json()["total"] == 1
    assert client.get("/api/dev/campaigns?to_version=17").json()["total"] == 0
    assert client.get("/api/dev/campaigns?q=campui").json()["total"] == 1
    assert client.get("/api/dev/campaigns?q=nonexistent").json()["total"] == 0

    # 3. GET /api/dev/campaigns/{id} returns full reconstructed campaign detail
    res_detail = client.get("/api/dev/campaigns/campui01")
    assert res_detail.status_code == 200
    detail = res_detail.json()
    assert detail["campaign_id"] == "campui01"
    assert "error_history" in detail
    assert "new_rules_created" in detail
    assert "existing_rules_modified" in detail
    assert "safe_auto_fixes_applied" in detail
    assert "manual_findings_detected" in detail
    assert "controlled_manual_interventions" in detail

    # 4. Downloadable JSON and Markdown endpoints
    res_json_dl = client.get("/api/dev/campaigns/campui01/report.json")
    assert res_json_dl.status_code == 200
    assert "attachment; filename=" in res_json_dl.headers.get("content-disposition", "")
    assert json.loads(res_json_dl.text)["campaign_id"] == "campui01"

    res_md_dl = client.get("/api/dev/campaigns/campui01/summary.md")
    assert res_md_dl.status_code == 200
    assert "# Migration Campaign Report" in res_md_dl.text

    # 5. Read-only enforcement: POST/PUT/DELETE must be rejected with 405
    assert client.post("/api/dev/campaigns").status_code == 405
    assert client.delete("/api/dev/campaigns/campui01").status_code == 405
    assert client.put("/api/dev/campaigns/campui01").status_code == 405

    # 6. Localhost-only Host header enforcement
    evil_client = TestClient(app, base_url="http://evil.example.com:8766")
    assert evil_client.get("/api/dev/campaigns").status_code == 403

    # 7. Path traversal & invalid ID protection
    assert client.get("/api/dev/campaigns/..%2F..%2Fetc%2Fpasswd").status_code in (400, 404)
    assert client.get("/api/dev/campaigns/bad$id").status_code == 400
    assert client.get("/api/dev/campaigns/nonexistent_id").status_code == 404


def test_commercial_product_strict_exclusion_boundary() -> None:
    """Prove the commercial odoo_migrator package, CLI, Web API, and static frontend bundle
    contain zero references, imports, routes, or commands from devtools/campaign."""
    repo_root = Path(__file__).resolve().parents[3]
    src_root = repo_root / "src" / "odoo_migrator"

    # 1. Dependency Direction Check: zero imports of devtools or campaign in src/odoo_migrator/
    assert not (src_root / "campaign").exists(), "src/odoo_migrator/campaign must not exist"

    for py_file in src_root.rglob("*.py"):
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("devtools"), (
                        f"Forbidden devtools import in {py_file}: {alias.name}"
                    )
                    assert "campaign" not in alias.name.split("."), (
                        f"Forbidden campaign import in {py_file}: {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("devtools"), (
                    f"Forbidden devtools from-import in {py_file}: {node.module}"
                )
                assert "campaign" not in node.module.split("."), (
                    f"Forbidden campaign from-import in {py_file}: {node.module}"
                )

    # 2. Commercial CLI Exclusion: 'campaign' and 'dashboard' must not exist in odoo-migrator CLI
    parser = create_commercial_parser()
    help_text = parser.format_help()
    assert "campaign" not in help_text.lower()
    assert "devtools" not in help_text.lower()
    with pytest.raises(SystemExit):
        commercial_main(["campaign", "status"])

    # Meanwhile, devtools.campaign CLI works independently
    with pytest.raises(SystemExit) as exc_info:
        campaign_main(["--help"])
    assert exc_info.value.code == 0

    # 3. Commercial Web API Exclusion: zero /api/dev or campaign routes in commercial FastAPI app
    commercial_app = create_commercial_web_app()
    route_paths = [getattr(r, "path", "") for r in commercial_app.routes]
    for path in route_paths:
        assert "campaign" not in path.lower(), f"Campaign route leaked into commercial web app: {path}"
        assert not path.startswith("/api/dev"), f"Dev API route leaked into commercial web app: {path}"

    # 4. Commercial Frontend Static Bundle Exclusion
    static_dir = src_root / "web" / "static"
    if static_dir.exists():
        for asset in static_dir.rglob("*"):
            if asset.is_file() and asset.suffix in {".js", ".html", ".css"}:
                content = asset.read_text(encoding="utf-8", errors="replace")
                assert "/api/dev/campaigns" not in content, (
                    f"Campaign API endpoint leaked into commercial frontend bundle: {asset}"
                )
                assert "Campaign Dashboard" not in content, (
                    f"Campaign Dashboard UI leaked into commercial frontend bundle: {asset}"
                )
