"""Tests for XML18-ACT-VIEW-MODE-TREE-001 handling of view_ids eval expressions."""

from pathlib import Path

from odoo_migrator.analysis import run_migration_scan
from odoo_migrator.config import Config, MigrationConfig, ProjectConfig
from odoo_migrator.fixers.engine import FixEngine


def _make_addon(tmp_path: Path, action_xml: str) -> Path:
    addon = tmp_path / "sample_action_addon"
    (addon / "views").mkdir(parents=True)
    (addon / "__init__.py").write_text("", encoding="utf-8")
    (addon / "__manifest__.py").write_text(
        "{'name': 'Sample Action', 'version': '16.0.1.0.0', 'depends': ['base'], 'data': ['views/action.xml']}\n",
        encoding="utf-8",
    )
    (addon / "views/action.xml").write_text(action_xml, encoding="utf-8")
    return addon


def test_view_ids_eval_tree_mode_detected_and_fixed(tmp_path: Path, monkeypatch) -> None:
    xml = (
        "<odoo>\n"
        "    <record id=\"sample_action\" model=\"ir.actions.act_window\">\n"
        "        <field name=\"name\">Sample</field>\n"
        "        <field name=\"res_model\">res.partner</field>\n"
        "        <field name=\"view_mode\">list,form</field>\n"
        "        <field name=\"view_ids\" eval=\"[(5, 0, 0),\n"
        "            (0, 0, {'view_mode': 'tree', 'view_id': ref('sample_tree')}),\n"
        "            (0, 0, {'view_mode': 'form', 'view_id': ref('sample_form')})]\"/>\n"
        "    </record>\n"
        "</odoo>\n"
    )
    addon = _make_addon(tmp_path, xml)
    monkeypatch.chdir(addon)
    cfg = Config(
        project=ProjectConfig(addons_paths=[str(tmp_path)]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )
    report, _ = run_migration_scan(cfg)
    findings = [f for f in report.findings if f.rule_id == "XML18-ACT-VIEW-MODE-TREE-001"]
    assert len(findings) == 1

    result = FixEngine().apply(findings[0], allow_dirty=True)
    assert result.changed and result.rule_id == "XML18-ACT-VIEW-MODE-TREE-001"
    updated = (tmp_path / "sample_action_addon/views/action.xml").read_text(encoding="utf-8")
    assert "'view_mode': 'list'" in updated
    assert "'view_mode': 'tree'" not in updated

    report_after, _ = run_migration_scan(cfg)
    assert not [f for f in report_after.findings if f.rule_id == "XML18-ACT-VIEW-MODE-TREE-001"]


def test_view_ids_eval_list_mode_negative(tmp_path: Path, monkeypatch) -> None:
    xml = (
        "<odoo>\n"
        "    <record id=\"sample_action\" model=\"ir.actions.act_window\">\n"
        "        <field name=\"name\">Sample</field>\n"
        "        <field name=\"res_model\">res.partner</field>\n"
        "        <field name=\"view_mode\">list,form</field>\n"
        "        <field name=\"view_ids\" eval=\"[(5, 0, 0),\n"
        "            (0, 0, {'view_mode': 'list', 'view_id': ref('sample_list')})]\"/>\n"
        "    </record>\n"
        "</odoo>\n"
    )
    addon = _make_addon(tmp_path, xml)
    monkeypatch.chdir(addon)
    cfg = Config(
        project=ProjectConfig(addons_paths=[str(tmp_path)]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )
    report, _ = run_migration_scan(cfg)
    assert not [f for f in report.findings if f.rule_id == "XML18-ACT-VIEW-MODE-TREE-001"]
