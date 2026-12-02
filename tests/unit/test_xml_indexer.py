"""Unit tests for strict target XML and view indexer."""

from pathlib import Path
from odoo_migrator.target_index.models import SourceOrigin
from odoo_migrator.target_index.xml_indexer import index_xml_file


def test_index_xml_views_and_records(tmp_path: Path):
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <record id="view_partner_form" model="ir.ui.view">
        <field name="name">res.partner.form</field>
        <field name="model">res.partner</field>
        <field name="priority">20</field>
        <field name="arch" type="xml">
            <form string="Partners">
                <sheet>
                    <field name="name"/>
                </sheet>
            </form>
        </field>
    </record>

    <record id="view_partner_inherit" model="ir.ui.view">
        <field name="name">res.partner.inherit</field>
        <field name="model">res.partner</field>
        <field name="inherit_id" ref="view_partner_form"/>
        <field name="arch" type="xml">
            <xpath expr="//field[@name='name']" position="after">
                <field name="email"/>
            </xpath>
        </field>
    </record>

    <template id="custom_template" inherit_id="base.web_layout">
        <div>Custom QWeb Content</div>
    </template>

    <menuitem id="menu_partner" name="Contacts"/>
</odoo>
"""
    xml_file = tmp_path / "partner_views.xml"
    xml_file.write_text(xml_content, encoding="utf-8")

    xmlids: dict = {}
    views: dict = {}
    diagnostics: list = []

    index_xml_file(
        file_path=xml_file,
        rel_path="base/views/partner_views.xml",
        module_name="base",
        origin=SourceOrigin.COMMUNITY,
        xmlids=xmlids,
        views=views,
        diagnostics=diagnostics,
    )

    assert "base.view_partner_form" in xmlids
    assert xmlids["base.view_partner_form"].is_view is True

    # View checks
    v1 = views["base.view_partner_form"]
    assert v1.model == "res.partner"
    assert v1.priority == 20
    assert "<form" in v1.arch

    v2 = views["base.view_partner_inherit"]
    assert v2.inherit_id == "base.view_partner_form"

    # Template checks
    assert "base.custom_template" in views
    t1 = views["base.custom_template"]
    assert t1.inherit_id == "base.web_layout"

    # Menuitem check
    assert "base.menu_partner" in xmlids
    assert xmlids["base.menu_partner"].model == "ir.ui.menu"

    assert len(diagnostics) == 0


def test_index_xml_strictly_rejects_malformed(tmp_path: Path):
    bad_xml = tmp_path / "malformed.xml"
    bad_xml.write_text("<odoo><record id='test'>unclosed", encoding="utf-8")

    xmlids: dict = {}
    views: dict = {}
    diagnostics: list = []

    index_xml_file(
        file_path=bad_xml,
        rel_path="base/views/malformed.xml",
        module_name="base",
        origin=SourceOrigin.COMMUNITY,
        xmlids=xmlids,
        views=views,
        diagnostics=diagnostics,
    )

    # Must NOT recover or index partial content
    assert len(xmlids) == 0
    assert len(views) == 0
    assert len(diagnostics) == 1
    assert diagnostics[0]["code"] == "TARGET_XML_SYNTAX_ERROR"
