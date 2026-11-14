"""Unit and integration tests for multi-version campaign runner & version-scoped rules/fixers."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from odoo_migrator.analysis import run_migration_scan
from odoo_migrator.campaign.config import (
    CampaignEnvironmentConfig,
    load_campaign_env,
    save_campaign_env,
)
from odoo_migrator.campaign.odoo_harness import build_odoo_install_command
from odoo_migrator.cli import main
from odoo_migrator.config import Config, MigrationConfig, ProjectConfig
from odoo_migrator.fixers.engine import FixEngine
from odoo_migrator.fixers.models import FixStatus
from odoo_migrator.rules.packs import (
    SUPPORTED_MIGRATION_PAIRS,
    compose_packs,
    get_migration_pair_coverage,
)
from odoo_migrator.rules.starter_rules import get_starter_rule_registry
from odoo_migrator.target_index.builder import build_target_index


def _create_fake_versions_root(base: Path) -> Path:
    """Create a fake `odoo_versions/` tree with v16, v17, v18, v19 installations."""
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
            "[options]\ndb_host = localhost\ndb_port = 5432\ndb_user = admin\ndb_password = admin\n",
            encoding="utf-8",
        )
    return root


def _create_multi_version_sample_addon(base: Path) -> Path:
    """Create a sample v16 addon containing 17, 18, and 19 patterns."""
    addons_dir = base / "customer_addons"
    mod = addons_dir / "sample_sale"
    (mod / "models").mkdir(parents=True, exist_ok=True)
    (mod / "views").mkdir(parents=True, exist_ok=True)

    (mod / "__manifest__.py").write_text(
        '{\n'
        '    "name": "Sample Sale",\n'
        '    "version": "16.0.1.0.0",\n'
        '    "depends": ["base"],\n'
        '    "data": ["views/sample_views.xml"],\n'
        '    "installable": True,\n'
        '}\n',
        encoding="utf-8",
    )
    (mod / "__init__.py").write_text("from . import models\n", encoding="utf-8")
    (mod / "models" / "__init__.py").write_text("from . import sample_model\n", encoding="utf-8")
    # Contains:
    # - `select=True` (16 -> 17+ removal: PY16-FIELD-PARAM-SELECT-001)
    # - `def create(self, vals):` without `@api.model_create_multi` (19: PY19-CREATE-MODEL-MULTI-001)
    (mod / "models" / "sample_model.py").write_text(
        "from odoo import fields, models\n\n\n"
        "class SampleOrder(models.Model):\n"
        "    _name = 'sample.order'\n"
        "    _description = 'Sample Order'\n\n"
        "    name = fields.Char(string='Name', select=True)\n\n"
        "    def create(self, vals):\n"
        "        return super().create(vals)\n",
        encoding="utf-8",
    )
    # Contains:
    # - `attrs="{'invisible': [('name', '=', False)]}"` (17+: XML17-VIEW-ATTRS-001)
    # - `<tree>` view tag (18+: XML18-VIEW-TREE-LIST-001)
    # - `<group expand="0" string="Group By">` inside `<search>` (19: XML19-SEARCH-GROUP-001)
    (mod / "views" / "sample_views.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<odoo>\n"
        '    <record id="view_sample_order_tree" model="ir.ui.view">\n'
        '        <field name="name">sample.order.tree</field>\n'
        '        <field name="model">sample.order</field>\n'
        '        <field name="arch" type="xml">\n'
        '            <tree string="Orders">\n'
        '                <field name="name" attrs="{\'invisible\': [(\'name\', \'=\', False)]}"/>\n'
        "            </tree>\n"
        "        </field>\n"
        "    </record>\n"
        '    <record id="view_sample_order_search" model="ir.ui.view">\n'
        '        <field name="name">sample.order.search</field>\n'
        '        <field name="model">sample.order</field>\n'
        '        <field name="arch" type="xml">\n'
        '            <search string="Search Orders">\n'
        '                <field name="name"/>\n'
        '                <group expand="0" string="Group By">\n'
        '                    <filter string="Name" name="group_name" context="{\'group_by\': \'name\'}"/>\n'
        "                </group>\n"
        "            </search>\n"
        "        </field>\n"
        "    </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )
    return addons_dir


def test_version_registry_discovery_and_transition_binding(tmp_path: Path) -> None:
    versions_root = _create_fake_versions_root(tmp_path)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root)

    assert sorted(env_cfg.versions.keys()) == [16, 17, 18, 19]

    env_file = tmp_path / "campaign_env.toml"
    save_campaign_env(env_cfg, env_file)
    reloaded = load_campaign_env(env_file)
    assert sorted(reloaded.versions.keys()) == [16, 17, 18, 19]

    for from_v, to_v in ((16, 17), (16, 18), (16, 19), (17, 18), (17, 19), (18, 19)):
        bound = reloaded.for_transition(from_v, to_v)
        assert bound.from_version == from_v
        assert bound.to_version == to_v
        assert bound.community_path.endswith(f"v{to_v}/odoo{to_v}")
        assert bound.enterprise_path.endswith(f"v{to_v}/enterprise-{to_v}.0")
        assert bound.odoo_bin.endswith(f"v{to_v}/odoo{to_v}/odoo-bin")
        assert bound.python_bin.endswith(f"v{to_v}/venv{to_v}/bin/python")
        assert bound.odoo_conf.endswith(f"v{to_v}/conf/v{to_v}.conf")
        assert bound.validate(target_version=to_v) == []


def test_unsupported_version_pairs_and_unconfigured_targets_fail_clearly(tmp_path: Path) -> None:
    versions_root = _create_fake_versions_root(tmp_path)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root)

    for bad_pair in ((15, 19), (16, 20), (18, 17), (17, 17)):
        assert bad_pair not in SUPPORTED_MIGRATION_PAIRS
        assert get_migration_pair_coverage(*bad_pair) == "unsupported"
        with pytest.raises(ValueError, match="Unsupported transition"):
            compose_packs(*bad_pair)
        with pytest.raises(ValueError, match="Unsupported migration version pair"):
            env_cfg.for_transition(*bad_pair)

    # Remove v18 from registry and verify clear error when requesting --to 18
    del env_cfg.versions[18]
    with pytest.raises(ValueError, match="Target Odoo version 18 is not configured"):
        env_cfg.for_transition(16, 18)


def test_target_specific_rule_applicability_16_to_17_18_19(tmp_path: Path) -> None:
    reg = get_starter_rule_registry()

    rules_16_17 = {r.rule_id for r in reg.active(16, 17)}
    rules_16_18 = {r.rule_id for r in reg.active(16, 18)}
    rules_16_19 = {r.rule_id for r in reg.active(16, 19)}

    # 16 -> 17 includes 17 changes (`attrs`, `select=True`), excludes 18 (`tree` -> `list`) and 19 (`create` multi, search group)
    assert "XML17-VIEW-ATTRS-001" in rules_16_17
    assert "PY16-FIELD-PARAM-SELECT-001" in rules_16_17
    assert "XML18-VIEW-TREE-LIST-001" not in rules_16_17
    assert "PY19-CREATE-MODEL-MULTI-001" not in rules_16_17
    assert "XML19-SEARCH-GROUP-001" not in rules_16_17

    # 16 -> 18 includes 17 and 18 changes (`attrs`, `<tree>` -> `<list>`), excludes 19-only rules
    assert "XML17-VIEW-ATTRS-001" in rules_16_18
    assert "XML18-VIEW-TREE-LIST-001" in rules_16_18
    assert "PY19-CREATE-MODEL-MULTI-001" not in rules_16_18
    assert "XML19-SEARCH-GROUP-001" not in rules_16_18
    assert "PY19-FIELD-UOM-CATEGORY-001" not in rules_16_18
    assert "MAN19-VERSION-PREFIX-001" not in rules_16_18

    # 16 -> 19 includes all of them
    assert "XML17-VIEW-ATTRS-001" in rules_16_19
    assert "XML18-VIEW-TREE-LIST-001" in rules_16_19
    assert "PY19-CREATE-MODEL-MULTI-001" in rules_16_19
    assert "XML19-SEARCH-GROUP-001" in rules_16_19
    assert "MAN19-VERSION-PREFIX-001" in rules_16_19

    # Verify actual scan & diagnostics on the sample addon for 16->17, 16->18, 16->19
    addons_dir = _create_multi_version_sample_addon(tmp_path)

    report_17, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=16, to_version=17),
            project=ProjectConfig(addons_paths=[str(addons_dir / "sample_sale")]),
        )
    )
    rids_17 = {f.rule_id for f in report_17.findings}
    assert "XML17-VIEW-ATTRS-001" in rids_17
    assert "PY16-FIELD-PARAM-SELECT-001" in rids_17
    assert "XML18-VIEW-TREE-LIST-001" not in rids_17
    assert "PY19-CREATE-MODEL-MULTI-001" not in rids_17
    assert "XML19-SEARCH-GROUP-001" not in rids_17
    assert any(d.get("code") == "PARTIAL_MIGRATION_PAIR_COVERAGE" for d in report_17.diagnostics)

    report_18, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=16, to_version=18),
            project=ProjectConfig(addons_paths=[str(addons_dir / "sample_sale")]),
        )
    )
    rids_18 = {f.rule_id for f in report_18.findings}
    assert "XML17-VIEW-ATTRS-001" in rids_18
    assert "XML18-VIEW-TREE-LIST-001" in rids_18
    assert "PY19-CREATE-MODEL-MULTI-001" not in rids_18
    assert "XML19-SEARCH-GROUP-001" not in rids_18
    assert any(d.get("code") == "PARTIAL_MIGRATION_PAIR_COVERAGE" for d in report_18.diagnostics)

    report_19, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=16, to_version=19),
            project=ProjectConfig(addons_paths=[str(addons_dir / "sample_sale")]),
        )
    )
    rids_19 = {f.rule_id for f in report_19.findings}
    assert "XML17-VIEW-ATTRS-001" in rids_19
    assert "XML18-VIEW-TREE-LIST-001" in rids_19
    assert "PY19-CREATE-MODEL-MULTI-001" in rids_19
    assert "XML19-SEARCH-GROUP-001" in rids_19
    assert not any(d.get("code") == "PARTIAL_MIGRATION_PAIR_COVERAGE" for d in report_19.diagnostics)


def test_fix_engine_blocks_cross_version_safe_auto_fixes(tmp_path: Path) -> None:
    """FixEngine must reject SAFE_AUTO fixes whose rule version bounds do not apply to engine target_version."""
    addons_dir = _create_multi_version_sample_addon(tmp_path)
    report_19, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=16, to_version=19),
            project=ProjectConfig(addons_paths=[str(addons_dir / "sample_sale")]),
        )
    )
    by_rule = {f.rule_id: f for f in report_19.findings}
    tree_finding = by_rule["XML18-VIEW-TREE-LIST-001"]
    search_finding = by_rule["XML19-SEARCH-GROUP-001"]

    # When target_version=17, XML18-VIEW-TREE-LIST-001 MUST be blocked by FixEngine
    engine_17 = FixEngine(source_version=16, target_version=17)
    res_17, plan_17 = engine_17.propose(tree_finding)
    assert res_17.status is FixStatus.SKIPPED_UNSAFE
    assert plan_17 is None
    assert "not applicable to migration 16 -> 17" in res_17.reason

    # When target_version=18, XML18-VIEW-TREE-LIST-001 is allowed
    xml_text = (addons_dir / "sample_sale" / "views" / "sample_views.xml").read_text(encoding="utf-8")
    engine_18 = FixEngine(source_version=16, target_version=18)
    res_18, plan_18 = engine_18.propose(tree_finding, original_content=xml_text)
    assert res_18.status is FixStatus.APPLIED
    assert plan_18 is not None

    # Finding for XML19-SEARCH-GROUP-001 (to_min=19, to_max=19) must be blocked on target_version=18
    res_19_on_18, plan_19_on_18 = engine_18.propose(search_finding)
    assert res_19_on_18.status is FixStatus.SKIPPED_UNSAFE
    assert plan_19_on_18 is None
    assert "not applicable to migration 16 -> 18" in res_19_on_18.reason


def test_target_index_builder_respects_target_version(tmp_path: Path) -> None:
    versions_root = _create_fake_versions_root(tmp_path)
    for ver in (17, 18, 19):
        idx = build_target_index(
            community_root=versions_root / f"v{ver}" / f"odoo{ver}",
            enterprise_root=versions_root / f"v{ver}" / f"enterprise-{ver}.0",
            cache_path=tmp_path / f"target-v{ver}-index.json",
            target_version=ver,
        )
        assert idx.metadata.target_version == ver


def test_campaign_run_cli_16_to_17_18_19_end_to_end(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_multi_version_sample_addon(tmp_path)
    env_file = tmp_path / "campaign_env.toml"
    campaigns_root = tmp_path / "campaigns"

    # 1. Run one-time setup with `--discover-root`
    rc_setup = main(
        [
            "campaign",
            "setup",
            "--discover-root",
            str(versions_root),
            "--env-file",
            str(env_file),
        ]
    )
    assert rc_setup == 0
    capsys.readouterr()

    # 2. Run `odoo-migrator campaign run --addons-path <path> --from 16 --to <ver>` for 17, 18, 19
    for target_ver, expected_coverage in ((17, "partial"), (18, "partial"), (19, "verified_full")):
        executed_cmds: list[list[str]] = []

        def fake_runner(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
            executed_cmds.append(cmd)
            log_path.write_text("2026-11-14 12:00:00,000 1 INFO db odoo.modules.loading: Modules loaded.\n", encoding="utf-8")
            return 0, False

        with (
            patch("odoo_migrator.campaign.db_manager.DisposableDbManager.create_disposable_db"),
            patch("odoo_migrator.campaign.db_manager.DisposableDbManager.drop_disposable_db", return_value=True),
            patch(
                "odoo_migrator.campaign.db_manager.DisposableDbManager.query_module_states",
                return_value={"sample_sale": "installed"},
            ),
            patch("odoo_migrator.campaign.odoo_harness._default_odoo_process_runner", side_effect=fake_runner),
        ):
            rc = main(
                [
                    "campaign",
                    "run",
                    "--addons-path",
                    str(addons_dir),
                    "--from",
                    "16",
                    "--to",
                    str(target_ver),
                    "--env-file",
                    str(env_file),
                    "--campaigns-root",
                    str(campaigns_root),
                ]
            )

        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["from_version"] == 16
        assert payload["to_version"] == target_ver
        assert payload["rule_coverage"] == expected_coverage
        assert payload["status"] == "completed_success"
        assert payload["verified_installed_modules"] == ["sample_sale"]
        assert Path(payload["campaign_dir"]).is_dir()
        assert Path(payload["campaign_state_json"]).is_file()
        assert Path(payload["next_action_json"]).is_file()
        assert Path(payload["latest_static_report_json"]).is_file()
        assert Path(payload["campaign_report_json"]).is_file()
        assert Path(payload["campaign_summary_md"]).is_file()
        assert json.loads(Path(payload["next_action_json"]).read_text(encoding="utf-8")) == payload["next_recommended_action"]

        # Verify target Odoo executable & Python venv matched `--to <target_ver>` on BOTH install and test DB runs
        assert len(executed_cmds) == 2
        install_cmd, test_cmd = executed_cmds[0], executed_cmds[1]
        for cmd_used in (install_cmd, test_cmd):
            assert cmd_used[0].endswith(f"v{target_ver}/venv{target_ver}/bin/python")
            assert cmd_used[1].endswith(f"v{target_ver}/odoo{target_ver}/odoo-bin")
        assert "--without-demo=all" in install_cmd
        assert "--test-enable" in test_cmd
        assert "--without-demo=all" not in test_cmd
        assert payload["module_test_statuses"] == {"sample_sale": "NO_TESTS_FOUND"}

        # Verify working copy transforms match target version rules!
        campaign_dir = Path(payload["campaign_report_json"]).parent
        working_xml = (
            campaign_dir / "working_addons" / "sample_sale" / "views" / "sample_views.xml"
        ).read_text(encoding="utf-8")

        # `attrs` is fixed in 17, 18, and 19
        assert "attrs=" not in working_xml
        assert 'invisible="name == False"' in working_xml

        if target_ver == 17:
            # `<tree>` is still valid in Odoo 17 and must NOT be rewritten to `<list>`
            assert "<tree" in working_xml
            assert "<list" not in working_xml
            # `<group expand="0" string="Group By">` is valid in Odoo 17
            assert 'expand="0"' in working_xml
        elif target_ver == 18:
            # `<tree>` is rewritten to `<list>` in Odoo 18
            assert "<list" in working_xml
            assert "<tree" not in working_xml
            # `<group expand="0" string="Group By">` is still valid in Odoo 18
            assert 'expand="0"' in working_xml
        elif target_ver == 19:
            # Both `<tree>` -> `<list>` and `<group>` search attribute stripping apply in Odoo 19
            assert "<list" in working_xml
            assert "<tree" not in working_xml
            assert 'expand="0"' not in working_xml
