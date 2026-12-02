"""Unit tests for the XML ir.ui.view type field tree-to-list rewriter."""

from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.fixers.models import FixStatus, PatchPlan
from odoo_migrator.fixers.rewriters.view_mode_tree_list import generate_xml_view_type_patch
from odoo_migrator.rules.starter_rules import XML18_VIEW_TYPE_TREE


def make_finding(file_path: str = "views/backup_view.xml", line: int = 5) -> Finding:
    return Finding(
        id=f"XML18_VIEW_TYPE:{file_path}:{line}",
        rule_id="XML18-VIEW-TYPE-TREE-001",
        file_path=file_path,
        start_line=line,
        end_line=line,
        fingerprint=f"fp_{line}",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Legacy tree value in ir.ui.view type field",
        message="Legacy tree value in ir.ui.view type field",
        suggestion="Replace tree with list",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )


def test_xml_view_type_tree_to_list():
    xml_content = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<odoo>\n'
        '    <record id="view_backup_config_tree" model="ir.ui.view">\n'
        '        <field name="name">db.backup.tree</field>\n'
        '        <field name="model">db.backup</field>\n'
        '        <field name="type">tree</field>\n'
        '        <field name="arch" type="xml">\n'
        '            <list>\n'
        '                <field name="host"/>\n'
        '            </list>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    finding = make_finding(line=6)
    plan = generate_xml_view_type_patch(finding, XML18_VIEW_TYPE_TREE, xml_content, {})
    assert isinstance(plan, PatchPlan)
    assert len(plan.edits) == 1

    transformed = plan.apply_in_memory(xml_content)
    assert '<field name="type">list</field>' in transformed
    assert '<field name="type">tree</field>' not in transformed


def test_xml_view_type_tree_already_fixed():
    xml_content = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<odoo>\n'
        '    <record id="view_backup_config_tree" model="ir.ui.view">\n'
        '        <field name="name">db.backup.tree</field>\n'
        '        <field name="model">db.backup</field>\n'
        '        <field name="type">list</field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    finding = make_finding(line=6)
    result = generate_xml_view_type_patch(finding, XML18_VIEW_TYPE_TREE, xml_content, {})
    assert result.status == FixStatus.SKIPPED_ALREADY_FIXED
