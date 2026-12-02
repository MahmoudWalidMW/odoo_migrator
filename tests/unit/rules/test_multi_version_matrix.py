"""Comprehensive multi-version rule & auto-fixer verification matrix (14..18 -> 17..19)."""

from pathlib import Path

import pytest

from odoo_migrator.analysis import run_migration_scan
from odoo_migrator.config import Config, MigrationConfig, ProjectConfig
from odoo_migrator.operations import execute
from odoo_migrator.migration_knowledge import (
    get_direct_renamed_fields,
    get_model_renames,
    get_removed_core_fields,
    get_unknown_field_parameters,
    remap_field_path,
)
from odoo_migrator.rules.packs import SUPPORTED_MIGRATION_PAIRS


def _make_addon(
    root: Path,
    name: str,
    manifest_body: str,
    files: dict[str, str],
) -> Path:
    mod_dir = root / name
    mod_dir.mkdir(parents=True, exist_ok=True)
    (mod_dir / "__manifest__.py").write_text(manifest_body, encoding="utf-8")
    (mod_dir / "__init__.py").write_text("", encoding="utf-8")
    for rel_path, content in files.items():
        fpath = mod_dir / rel_path
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_text(content, encoding="utf-8")
    return mod_dir


def test_supported_migration_pairs_complete_matrix() -> None:
    expected = {
        (14, 17), (14, 18), (14, 19),
        (15, 17), (15, 18), (15, 19),
        (16, 17), (16, 18), (16, 19),
        (17, 18), (17, 19),
        (18, 19),
    }
    assert set(SUPPORTED_MIGRATION_PAIRS) == expected


def test_versioned_knowledge_gates_by_target_version() -> None:
    # 17+: stock.move.quantity_done -> quantity; legacy unknown field parameters
    assert ("stock.move", "quantity_done") in get_direct_renamed_fields(17)
    assert ("stock.move.line", "qty_done") in get_direct_renamed_fields(17)
    assert "states" in get_unknown_field_parameters(17)
    assert "oldname" in get_unknown_field_parameters(17)
    assert "auto_join" not in get_unknown_field_parameters(17)
    assert "auto_join" not in get_unknown_field_parameters(18)
    assert "auto_join" in get_unknown_field_parameters(19)

    # 18+: account.payment.ref -> memo (NOT in 17)
    assert ("account.payment", "ref") not in get_direct_renamed_fields(17)
    assert get_direct_renamed_fields(18)[("account.payment", "ref")] == "memo"
    assert get_direct_renamed_fields(19)[("account.payment", "ref")] == "memo"

    # 19-only: product_uom, taxes_id, mobile, groups_id, hr.contract, uom.category
    for ver in (17, 18):
        renames = get_direct_renamed_fields(ver)
        removed = get_removed_core_fields(ver)
        models = get_model_renames(ver)
        assert ("purchase.order.line", "product_uom") not in renames
        assert ("purchase.order.line", "taxes_id") not in renames
        assert ("sale.order.line", "product_uom") not in renames
        assert ("sale.order.line", "tax_id") not in renames
        assert ("res.partner", "mobile") not in renames
        assert ("res.users", "groups_id") not in renames
        assert ("stock.move", "scrapped") not in removed
        assert "hr.contract" not in models
        assert remap_field_path("order_line.product_uom", "sale.order", target_version=ver) == (
            "order_line.product_uom",
            None,
        )

    assert get_direct_renamed_fields(19)[("purchase.order.line", "product_uom")] == "product_uom_id"
    assert get_direct_renamed_fields(19)[("res.partner", "mobile")] == "phone"
    assert get_model_renames(19)["hr.contract"] == "hr.version"
    assert remap_field_path("order_line.product_uom", "sale.order", target_version=19)[0] == "order_line.product_uom_id"
    assert remap_field_path("move_ids.quantity_done", "stock.picking", target_version=17)[0] == "move_ids.quantity"


@pytest.mark.parametrize("target_ver", [17, 18])
def test_zero_false_positives_for_odoo19_only_items_on_17_and_18(tmp_path: Path, target_ver: int) -> None:
    """Items valid in Odoo 17 and 18 (removed/renamed only in 19) must NOT trigger findings on --to 17 or --to 18."""
    mod = _make_addon(
        tmp_path,
        "valid_pre19_mod",
        (
            "{\n"
            '    "name": "Valid Pre-19",\n'
            f'    "version": "{target_ver}.0.1.0.0",\n'
            '    "depends": ["base", "sale", "purchase", "stock", "hr", "uom", "l10n_gcc_invoice"],\n'
            '    "data": ["security/ir.model.access.csv", "views/views.xml"],\n'
            "}\n"
        ),
        {
            "models/__init__.py": "from . import custom\n",
            "models/custom.py": (
                "from odoo import fields, models\n\n"
                "class CustomModel(models.Model):\n"
                "    _name = 'custom.pre19'\n"
                "    _description = 'Custom Pre-19'\n\n"
                "    uom_categ_id = fields.Many2one('uom.category', auto_join=True)\n"
                "    svl_id = fields.Many2one('stock.valuation.layer')\n"
                "    contract_id = fields.Many2one('hr.contract')\n"
                "    partner_mobile = fields.Char(related='partner_id.mobile')\n"
                "    partner_id = fields.Many2one('res.partner')\n\n"
                "    def check_picking(self, picking, pol):\n"
                "        moves = picking.move_ids_without_package\n"
                "        return moves, pol.product_uom, pol.taxes_id, self.env.user.groups_id\n"
            ),
            "security/ir.model.access.csv": (
                "id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
                "access_uom_categ_user,uom.category.user,uom.model_uom_category,base.group_user,1,0,0,0\n"
            ),
            "views/views.xml": (
                '<?xml version="1.0" encoding="utf-8"?>\n'
                "<odoo>\n"
                '    <record id="view_pol_inh" model="ir.ui.view">\n'
                '        <field name="name">pol.inh</field>\n'
                '        <field name="model">purchase.order.line</field>\n'
                '        <field name="arch" type="xml">\n'
                "            <list>\n"
                '                <field name="product_uom"/>\n'
                '                <field name="taxes_id" widget="many2many_tags"/>\n'
                "            </list>\n"
                "        </field>\n"
                "    </record>\n"
                '    <record id="view_hr_contract_inh" model="ir.ui.view">\n'
                '        <field name="name">hr.contract.inh</field>\n'
                '        <field name="model">hr.contract</field>\n'
                '        <field name="arch" type="xml">\n'
                "            <form><field name=\"name\"/></form>\n"
                "        </field>\n"
                "    </record>\n"
                '    <record id="view_move_inh" model="ir.ui.view">\n'
                '        <field name="name">stock.move.inh</field>\n'
                '        <field name="model">stock.move</field>\n'
                '        <field name="arch" type="xml">\n'
                '            <list decoration-muted="scrapped == True">\n'
                '                <field name="scrapped"/>\n'
                "            </list>\n"
                "        </field>\n"
                "    </record>\n"
                '    <template id="report_gcc_inh" inherit_id="l10n_gcc_invoice.arabic_english_invoice">\n'
                '        <xpath expr="//div" position="inside">\n'
                '            <span t-field="o.partner_id.mobile"/>\n'
                "        </xpath>\n"
                "    </template>\n"
                "</odoo>\n"
            ),
        },
    )

    report, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=16, to_version=target_ver),
            project=ProjectConfig(addons_paths=[str(mod)]),
        )
    )
    assert report.findings == [], f"Unexpected findings for 16->{target_ver}: {[f.rule_id for f in report.findings]}"


def test_zero_false_positives_for_odoo18_items_on_target_17(tmp_path: Path) -> None:
    """Items valid in Odoo 17 (removed/changed in 18+) must NOT trigger findings on --to 17."""
    mod = _make_addon(
        tmp_path,
        "valid_v17_mod",
        (
            "{\n"
            '    "name": "Valid V17",\n'
            '    "version": "17.0.1.0.0",\n'
            '    "depends": ["base", "account"],\n'
            '    "data": ["views/views.xml"],\n'
            "}\n"
        ),
        {
            "views/views.xml": (
                '<?xml version="1.0" encoding="utf-8"?>\n'
                "<odoo>\n"
                '    <record id="view_payment_tree" model="ir.ui.view">\n'
                '        <field name="name">account.payment.tree</field>\n'
                '        <field name="model">account.payment</field>\n'
                '        <field name="arch" type="xml">\n'
                '            <tree string="Payments">\n'
                '                <field name="ref"/>\n'
                "            </tree>\n"
                "        </field>\n"
                "    </record>\n"
                '    <record id="action_payments" model="ir.actions.act_window">\n'
                '        <field name="name">Payments</field>\n'
                '        <field name="res_model">account.payment</field>\n'
                '        <field name="view_mode">tree,form</field>\n'
                "    </record>\n"
                '    <record id="cron_sync" model="ir.cron">\n'
                '        <field name="name">Sync</field>\n'
                '        <field name="numbercall">-1</field>\n'
                '        <field name="doall" eval="False"/>\n'
                "    </record>\n"
                "</odoo>\n"
            ),
        },
    )

    report_17, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=16, to_version=17),
            project=ProjectConfig(addons_paths=[str(mod)]),
        )
    )
    assert report_17.findings == []

    # Now scan the exact same module targeting 18: all 4 Odoo 18 changes MUST be caught!
    report_18, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=17, to_version=18),
            project=ProjectConfig(addons_paths=[str(mod)]),
        )
    )
    rids_18 = {f.rule_id for f in report_18.findings}
    assert "MAN19-VERSION-PREFIX-001" in rids_18
    assert "XML18-VIEW-TREE-LIST-001" in rids_18
    assert "XML18-ACT-VIEW-MODE-TREE-001" in rids_18
    assert "XML19-VIEW-FIELD-RENAME-001" in rids_18
    assert "XML19-CRON-NUMBERCALL-001" in rids_18
    assert "XML19-CRON-DOALL-001" in rids_18


def test_auto_fix_14_to_17_and_15_to_18_and_legacy_debt_17_to_19(tmp_path: Path) -> None:
    """Verify end-to-end SAFE_AUTO transforms produce exact target-version output across 14->17, 15->18, and 17->19."""
    # 1) 14 -> 17: manifest becomes 17.0.1.0.0, attrs becomes inline modifier, <tree> stays <tree>!
    mod_14 = _make_addon(
        tmp_path / "case_14_17",
        "legacy_14",
        (
            "{\n"
            '    "name": "Legacy 14",\n'
            '    "version": "14.0.1.0.0",\n'
            '    "depends": ["base", "stock"],\n'
            '    "data": ["views/move_views.xml"],\n'
            "}\n"
        ),
        {
            "models/__init__.py": "from . import move\n",
            "models/move.py": (
                "from odoo import fields, models\n\n"
                "class CustomMove(models.Model):\n"
                "    _name = 'custom.move'\n"
                "    _description = 'Custom Move'\n\n"
                "    code = fields.Char(select=True)\n"
            ),
            "views/move_views.xml": (
                '<?xml version="1.0" encoding="utf-8"?>\n'
                "<odoo>\n"
                '    <record id="view_move_tree_14" model="ir.ui.view">\n'
                '        <field name="name">stock.move.tree.14</field>\n'
                '        <field name="model">stock.move</field>\n'
                '        <field name="arch" type="xml">\n'
                "            <tree>\n"
                '                <field name="quantity_done" attrs="{\'readonly\': [(\'state\', \'=\', \'done\')]}"/>\n'
                "            </tree>\n"
                "        </field>\n"
                "    </record>\n"
                "</odoo>\n"
            ),
        },
    )
    res_14_17 = execute(
        "fix",
        {
            "addons_paths": [str(mod_14)],
            "from_version": 14,
            "to_version": 17,
            "safe": True,
            "allow_dirty": True,
            "no_backup": True,
        },
    )
    assert res_14_17["exit_code"] == 0
    assert '"17.0.1.0.0"' in (mod_14 / "__manifest__.py").read_text(encoding="utf-8")
    assert "select=" not in (mod_14 / "models/move.py").read_text(encoding="utf-8")
    xml_17 = (mod_14 / "views/move_views.xml").read_text(encoding="utf-8")
    assert "<tree>" in xml_17
    assert 'name="quantity"' in xml_17
    assert "attrs=" not in xml_17

    # 2) 15 -> 18: manifest becomes 18.0.2.1.0, <tree> becomes <list>, payment.ref becomes memo
    mod_15 = _make_addon(
        tmp_path / "case_15_18",
        "legacy_15",
        (
            "{\n"
            '    "name": "Legacy 15",\n'
            '    "version": "15.0.2.1.0",\n'
            '    "depends": ["base", "account"],\n'
            '    "data": ["views/pay_views.xml"],\n'
            "}\n"
        ),
        {
            "views/pay_views.xml": (
                '<?xml version="1.0" encoding="utf-8"?>\n'
                "<odoo>\n"
                '    <record id="view_pay_tree_15" model="ir.ui.view">\n'
                '        <field name="name">account.payment.tree.15</field>\n'
                '        <field name="model">account.payment</field>\n'
                '        <field name="arch" type="xml">\n'
                "            <tree>\n"
                '                <field name="ref"/>\n'
                "            </tree>\n"
                "        </field>\n"
                "    </record>\n"
                "</odoo>\n"
            ),
        },
    )
    res_15_18 = execute(
        "fix",
        {
            "addons_paths": [str(mod_15)],
            "from_version": 15,
            "to_version": 18,
            "safe": True,
            "allow_dirty": True,
            "no_backup": True,
        },
    )
    assert res_15_18["exit_code"] == 0
    assert '"18.0.2.1.0"' in (mod_15 / "__manifest__.py").read_text(encoding="utf-8")
    xml_18 = (mod_15 / "views/pay_views.xml").read_text(encoding="utf-8")
    assert "<list>" in xml_18
    assert "<tree>" not in xml_18
    assert 'name="memo"' in xml_18

    # 3) 17 -> 19 with forgotten legacy v16 debt (`attrs=` + `select=True` + `<tree>`) is caught & fixed!
    mod_17_debt = _make_addon(
        tmp_path / "case_17_19_debt",
        "debt_17",
        (
            "{\n"
            '    "name": "Debt 17",\n'
            '    "version": "17.0.1.0.0",\n'
            '    "depends": ["base"],\n'
            '    "data": ["views/debt_views.xml"],\n'
            "}\n"
        ),
        {
            "models/__init__.py": "from . import debt\n",
            "models/debt.py": (
                "from odoo import fields, models\n\n"
                "class DebtModel(models.Model):\n"
                "    _name = 'debt.model'\n"
                "    _description = 'Debt Model'\n\n"
                "    name = fields.Char(select=True)\n"
            ),
            "views/debt_views.xml": (
                '<?xml version="1.0" encoding="utf-8"?>\n'
                "<odoo>\n"
                '    <record id="view_debt_tree" model="ir.ui.view">\n'
                '        <field name="name">debt.model.tree</field>\n'
                '        <field name="model">debt.model</field>\n'
                '        <field name="arch" type="xml">\n'
                "            <tree>\n"
                '                <field name="name" attrs="{\'invisible\': [(\'name\', \'=\', False)]}"/>\n'
                "            </tree>\n"
                "        </field>\n"
                "    </record>\n"
                "</odoo>\n"
            ),
        },
    )
    cfg_17_19 = Config(
        migration=MigrationConfig(from_version=17, to_version=19),
        project=ProjectConfig(addons_paths=[str(mod_17_debt)]),
    )
    report_17_19, _ = run_migration_scan(cfg_17_19)
    rids_debt = {f.rule_id for f in report_17_19.findings}
    assert "XML17-VIEW-ATTRS-001" in rids_debt
    assert "PY16-FIELD-PARAM-SELECT-001" in rids_debt
    assert "XML18-VIEW-TREE-LIST-001" in rids_debt

    res_17_19 = execute(
        "fix",
        {
            "addons_paths": [str(mod_17_debt)],
            "from_version": 17,
            "to_version": 19,
            "safe": True,
            "allow_dirty": True,
            "no_backup": True,
        },
    )
    assert res_17_19["exit_code"] == 0
    assert '"19.0.1.0.0"' in (mod_17_debt / "__manifest__.py").read_text(encoding="utf-8")
    assert "select=" not in (mod_17_debt / "models/debt.py").read_text(encoding="utf-8")
    xml_19 = (mod_17_debt / "views/debt_views.xml").read_text(encoding="utf-8")
    assert "<list>" in xml_19
    assert "attrs=" not in xml_19
    assert 'invisible="name == False"' in xml_19


def test_phase15_14_15_16_rules_and_version_boundaries(tmp_path: Path) -> None:
    """Verify Phase 1.5 rules: email_re (18+), track_visibility, column_invisible, openerp, t-esc, fields_view_get, read_group (19)."""
    # 1) Legacy 14 addon with __openerp__.py, <openerp>, track_visibility, fields_view_get, read_group, email_re, list invisible='1', parent.* attrs, t-esc
    mod_dir = tmp_path / "legacy_erp_14"
    (mod_dir / "models").mkdir(parents=True, exist_ok=True)
    (mod_dir / "views").mkdir(parents=True, exist_ok=True)
    (mod_dir / "__openerp__.py").write_text(
        '{\n    "name": "Legacy ERP 14",\n    "version": "17.0.1.0.0",\n    "depends": ["base", "mail"],\n    "data": ["views/views.xml"],\n}\n',
        encoding="utf-8",
    )
    (mod_dir / "__init__.py").write_text("from . import models\n", encoding="utf-8")
    (mod_dir / "models" / "__init__.py").write_text("from . import erp\n", encoding="utf-8")
    (mod_dir / "models" / "erp.py").write_text(
        "from odoo import api, fields, models\n"
        "from odoo.tools import email_re\n\n"
        "class LegacyErp(models.Model):\n"
        "    _name = 'legacy.erp'\n"
        "    _inherit = ['mail.thread']\n"
        "    _description = 'Legacy ERP'\n\n"
        "    name = fields.Char(track_visibility='onchange')\n"
        "    note = fields.Text(track_visibility='never')\n\n"
        "    @api.model\n"
        "    def fields_view_get(self, view_id=None, view_type='form', toolbar=False, submenu=False):\n"
        "        return {}\n\n"
        "    @api.model\n"
        "    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):\n"
        "        return super().read_group(domain, fields, groupby, offset=offset, limit=limit, orderby=orderby, lazy=lazy)\n",
        encoding="utf-8",
    )
    (mod_dir / "views" / "views.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<openerp>\n"
        "    <data>\n"
        '        <record id="view_erp_tree" model="ir.ui.view">\n'
        '            <field name="name">legacy.erp.tree</field>\n'
        '            <field name="model">legacy.erp</field>\n'
        '            <field name="arch" type="xml">\n'
        "                <tree>\n"
        '                    <field name="name" attrs="{\'invisible\': [(\'parent.hide_name\', \'=\', True)]}"/>\n'
        '                    <field name="note" invisible="1"/>\n'
        "                </tree>\n"
        "            </field>\n"
        "        </record>\n"
        '        <record id="view_erp_form" model="ir.ui.view">\n'
        '            <field name="name">legacy.erp.form</field>\n'
        '            <field name="model">legacy.erp</field>\n'
        '            <field name="arch" type="xml">\n'
        "                <form>\n"
        '                    <field name="note" invisible="1"/>\n'
        "                </form>\n"
        "            </field>\n"
        "        </record>\n"
        '        <template id="report_erp">\n'
        '            <div><span t-esc="doc.name"/></div>\n'
        "        </template>\n"
        "    </data>\n"
        "</openerp>\n",
        encoding="utf-8",
    )

    # On 14 -> 17: email_re (18+) and read_group (19) MUST NOT fire; all 14-17 rules MUST fire!
    rep_17, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=14, to_version=17),
            project=ProjectConfig(addons_paths=[str(mod_dir)]),
        )
    )
    rids_17 = {f.rule_id for f in rep_17.findings}
    assert "MAN16-LEGACY-OPENERP-MANIFEST-001" in rids_17
    assert "PY16-FIELD-TRACK-VISIBILITY-001" in rids_17
    assert "PY16-ORM-FIELDS-VIEW-GET-001" in rids_17
    assert "XML16-LEGACY-OPENERP-ROOT-001" in rids_17
    assert "XML17-LIST-COLUMN-INVISIBLE-001" in rids_17
    assert "XML17-QWEB-T-ESC-001" in rids_17
    assert "PY19-IMPORT-TOOLS-EMAIL-RE-001" not in rids_17
    assert "PY19-ORM-READ-GROUP-001" not in rids_17

    # On 14 -> 18: email_re DOES fire, read_group (19) still does NOT fire!
    rep_18, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=14, to_version=18),
            project=ProjectConfig(addons_paths=[str(mod_dir)]),
        )
    )
    rids_18 = {f.rule_id for f in rep_18.findings}
    assert "PY19-IMPORT-TOOLS-EMAIL-RE-001" in rids_18
    assert "PY19-ORM-READ-GROUP-001" not in rids_18

    # On 14 -> 19: read_group ALSO fires!
    rep_19, _ = run_migration_scan(
        Config(
            migration=MigrationConfig(from_version=14, to_version=19),
            project=ProjectConfig(addons_paths=[str(mod_dir)]),
        )
    )
    assert "PY19-ORM-READ-GROUP-001" in {f.rule_id for f in rep_19.findings}

    # Apply safe fixes for 14 -> 17 and verify exact AST/XML output!
    res = execute(
        "fix",
        {
            "addons_paths": [str(mod_dir)],
            "from_version": 14,
            "to_version": 17,
            "safe": True,
            "allow_dirty": True,
            "no_backup": True,
        },
    )
    assert res["exit_code"] == 0

    py_out = (mod_dir / "models" / "erp.py").read_text(encoding="utf-8")
    assert "name = fields.Char(tracking=True)" in py_out
    assert "track_visibility" not in py_out
    assert "from odoo.tools import email_re" in py_out  # Untouched on target 17!

    xml_out = (mod_dir / "views" / "views.xml").read_text(encoding="utf-8")
    assert "<odoo>" in xml_out and "</odoo>" in xml_out
    assert "<openerp>" not in xml_out
    assert "<tree>" in xml_out  # Untouched on target 17!
    assert 'column_invisible="parent.hide_name == True"' in xml_out
    assert 'name="note" column_invisible="True"' in xml_out
    assert '<form>\n                    <field name="note" invisible="1"/>' in xml_out  # Form invisible='1' preserved!
    assert '<span t-out="doc.name"/>' in xml_out

