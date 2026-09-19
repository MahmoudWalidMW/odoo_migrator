"""Unit tests for the XML tree-to-list source-preserving rewriter."""

from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.fixers.models import FixStatus, PatchPlan
from odoo_migrator.fixers.rewriters.xml_tree_list import generate_xml_tree_list_patch
from odoo_migrator.rules.starter_rules import XML18_TREE_TO_LIST


def make_finding(file_path: str = "views/partner.xml", line: int = 4) -> Finding:
    return Finding(
        id=f"XML18:{file_path}:{line}",
        rule_id="XML18-VIEW-TREE-LIST-001",
        file_path=file_path,
        start_line=line,
        end_line=line,
        fingerprint=f"fp_{line}",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Legacy tree view",
        message="Legacy tree view element",
        suggestion="Rename to list",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )


def test_xml_tree_to_list_basic():
    xml_content = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<odoo>\n'
        '    <record id="view_partner_tree" model="ir.ui.view">\n'
        '        <field name="name">res.partner.tree</field>\n'
        '        <field name="model">res.partner</field>\n'
        '        <field name="arch" type="xml">\n'
        '            <tree string="Partners">\n'
        '                <field name="name"/>\n'
        '            </tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    finding = make_finding(line=7)
    plan = generate_xml_tree_list_patch(finding, XML18_TREE_TO_LIST, xml_content, {})
    assert isinstance(plan, PatchPlan)
    assert len(plan.edits) == 2

    transformed = plan.apply_in_memory(xml_content)
    assert "<list string=\"Partners\">" in transformed
    assert "</list>" in transformed
    assert "<tree" not in transformed


def test_xml_tree_to_list_preserves_comments_and_xpath():
    """Verify that comments mentioning tree and xpath expressions are NOT mutated."""
    xml_content = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<odoo>\n'
        '    <!-- Notice: legacy <tree> comment must be preserved -->\n'
        '    <record id="view_test" model="ir.ui.view">\n'
        '        <field name="name">test.view</field>\n'
        '        <field name="model">test.model</field>\n'
        '        <field name="arch" type="xml">\n'
        '            <xpath expr="//tree/field[@name=\'state\']" position="after">\n'
        '                <field name="note"/>\n'
        '            </xpath>\n'
        '            <tree string=\'Special "Quotes" &amp; Multi\'>\n'
        '                <field name="name"/>\n'
        '            </tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    finding = make_finding(line=11)
    plan = generate_xml_tree_list_patch(finding, XML18_TREE_TO_LIST, xml_content, {})
    assert isinstance(plan, PatchPlan)

    transformed = plan.apply_in_memory(xml_content)

    # Comments and XPath must remain byte-for-byte identical
    assert '<!-- Notice: legacy <tree> comment must be preserved -->' in transformed
    assert '<xpath expr="//tree/field[@name=\'state\']" position="after">' in transformed
    # View tree must be renamed
    assert "<list string='Special \"Quotes\" &amp; Multi'>" in transformed
    assert "</list>" in transformed


def test_xml_tree_to_list_self_closing():
    xml_content = (
        '<odoo>\n'
        '    <record id="view_empty" model="ir.ui.view">\n'
        '        <field name="arch" type="xml">\n'
        '            <tree string="Empty View" />\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    finding = make_finding(line=4)
    plan = generate_xml_tree_list_patch(finding, XML18_TREE_TO_LIST, xml_content, {})
    assert isinstance(plan, PatchPlan)
    assert len(plan.edits) == 1

    transformed = plan.apply_in_memory(xml_content)
    assert '<list string="Empty View" />' in transformed


def test_xml_tree_already_fixed_returns_skipped():
    xml_content = (
        '<odoo>\n'
        '    <record id="view_list" model="ir.ui.view">\n'
        '        <field name="arch" type="xml">\n'
        '            <list string="Partners">\n'
        '                <field name="name"/>\n'
        '            </list>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    finding = make_finding(line=4)
    res = generate_xml_tree_list_patch(finding, XML18_TREE_TO_LIST, xml_content, {})
    assert res.status == FixStatus.SKIPPED_ALREADY_FIXED


def test_xml_tree_malformed_returns_skipped_unsafe():
    malformed_xml = "<odoo><record><tree><unclosed></tree></record></odoo>"
    finding = make_finding(line=1)
    res = generate_xml_tree_list_patch(finding, XML18_TREE_TO_LIST, malformed_xml, {})
    assert res.status == FixStatus.SKIPPED_UNSAFE
    assert "malformed" in res.reason


def test_xml_tree_stale_finding():
    xml_content = (
        '<odoo>\n'
        '    <record id="v1" model="ir.ui.view">\n'
        '        <field name="arch" type="xml">\n'
        '            <tree><field name="a"/></tree>\n'
        '        </field>\n'
        '    </record>\n'
        '    <record id="v2" model="ir.ui.view">\n'
        '        <field name="arch" type="xml">\n'
        '            <tree><field name="b"/></tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    # Line 99 does not exist
    finding = make_finding(line=99)
    res = generate_xml_tree_list_patch(finding, XML18_TREE_TO_LIST, xml_content, {})
    assert res.status == FixStatus.SKIPPED_STALE
