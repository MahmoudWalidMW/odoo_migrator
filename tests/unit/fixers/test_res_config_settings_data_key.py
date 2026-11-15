"""Tests for XML19-RES-CONFIG-SETTINGS-001 handling of @data-key XPath locators."""

from pathlib import Path

from odoo_migrator.config import Config, MigrationConfig, ProjectConfig
from odoo_migrator.fixers.engine import FixEngine
from odoo_migrator.analysis import run_migration_scan


def _make_addon(tmp_path: Path, view_xml: str) -> Path:
    addon = tmp_path / "sample_settings_addon"
    (addon / "views").mkdir(parents=True)
    (addon / "__init__.py").write_text("", encoding="utf-8")
    (addon / "__manifest__.py").write_text(
        "{'name': 'Sample Settings', 'version': '16.0.1.0.0', 'depends': ['account'], 'data': ['views/settings.xml']}\n",
        encoding="utf-8",
    )
    (addon / "views/settings.xml").write_text(view_xml, encoding="utf-8")
    return addon


def test_res_config_settings_data_key_xpath_detected_and_fixed(tmp_path: Path, monkeypatch) -> None:
    xml = (
        "<odoo>\n"
        "    <record id=\"sample_settings_view\" model=\"ir.ui.view\">\n"
        "        <field name=\"name\">sample.settings.inherit</field>\n"
        "        <field name=\"model\">res.config.settings</field>\n"
        "        <field name=\"inherit_id\" ref=\"account.res_config_settings_view_form\"/>\n"
        "        <field name=\"arch\" type=\"xml\">\n"
        "            <xpath expr=\"//div[@data-key='account']\" position=\"inside\">\n"
        "                <block title=\"Sample\">\n"
        "                    <setting><field name=\"company_id\"/></setting>\n"
        "                </block>\n"
        "            </xpath>\n"
        "        </field>\n"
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
    findings = [f for f in report.findings if f.rule_id == "XML19-RES-CONFIG-SETTINGS-001"]
    assert len(findings) == 1

    result = FixEngine().apply(findings[0], allow_dirty=True)
    assert result.changed and result.rule_id == "XML19-RES-CONFIG-SETTINGS-001"
    updated = (tmp_path / "sample_settings_addon/views/settings.xml").read_text(encoding="utf-8")
    assert "//app[@name='account']" in updated
    assert "@data-key" not in updated


def test_res_config_settings_app_name_negative(tmp_path: Path, monkeypatch) -> None:
    xml = (
        "<odoo>\n"
        "    <record id=\"sample_settings_view\" model=\"ir.ui.view\">\n"
        "        <field name=\"name\">sample.settings.inherit</field>\n"
        "        <field name=\"model\">res.config.settings</field>\n"
        "        <field name=\"inherit_id\" ref=\"account.res_config_settings_view_form\"/>\n"
        "        <field name=\"arch\" type=\"xml\">\n"
        "            <xpath expr=\"//app[@name='account']\" position=\"inside\">\n"
        "                <block title=\"Sample\">\n"
        "                    <setting><field name=\"company_id\"/></setting>\n"
        "                </block>\n"
        "            </xpath>\n"
        "        </field>\n"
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
    assert not any(f.rule_id == "XML19-RES-CONFIG-SETTINGS-001" for f in report.findings)
