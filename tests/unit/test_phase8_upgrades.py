"""Unit and integration tests for Phase 8 practical migration upgrades."""

from pathlib import Path
import pytest

from odoo_migrator.analysis import run_migration_scan
from odoo_migrator.config import Config, MigrationConfig, ProjectConfig, TargetConfig, merge_cli_overrides
from odoo_migrator.operations import execute
from odoo_migrator.fixers.engine import FixEngine
from odoo_migrator.fixers.models import FixStatus
from odoo_migrator.rules.engine import RuleEngine
from odoo_migrator.rules.starter_rules import (
    build_starter_evaluator_registry,
    get_starter_rule_registry,
)
from odoo_migrator.scanners import ManifestScanner, PythonScanner, XmlScanner
from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import (
    SourceOrigin,
    TargetIndexData,
    TargetIndexMetadata,
    TargetLocation,
    TargetModelInfo,
    TargetModuleInfo,
    TargetViewInfo,
    TargetXmlIdInfo,
)

FIXTURES_DIR = Path(__file__).parents[1] / "fixtures"


@pytest.fixture
def rule_engine():
    return RuleEngine(
        get_starter_rule_registry(),
        evaluators=build_starter_evaluator_registry(),
    )


@pytest.fixture
def complete_rich_target_index():
    """Build a complete TargetSourceIndex with modules, models, xmlids, and primary views."""
    loc = TargetLocation(SourceOrigin.COMMUNITY, "base", "base/views/res_partner_views.xml", 1)
    modules = {
        "base": TargetModuleInfo("base", SourceOrigin.COMMUNITY, "base/__manifest__.py"),
        "web": TargetModuleInfo("web", SourceOrigin.COMMUNITY, "web/__manifest__.py"),
        "account": TargetModuleInfo("account", SourceOrigin.COMMUNITY, "account/__manifest__.py"),
    }
    models = {
        "res.partner": [
            TargetModelInfo(
                name="res.partner",
                class_name="ResPartner",
                location=loc,
            )
        ],
        "res.company": [
            TargetModelInfo(
                name="res.company",
                class_name="ResCompany",
                location=loc,
            )
        ],
    }
    parent_arch = (
        "<form string='Partner'>"
        "<sheet><group><field name='name'/><field name='email'/></group></sheet>"
        "</form>"
    )
    views = {
        "base.view_partner_form": TargetViewInfo(
            xmlid="base.view_partner_form",
            name="res.partner.form",
            model="res.partner",
            inherit_id=None,
            location=loc,
            arch=parent_arch,
        ),
    }
    xmlids = {
        "base.view_partner_form": TargetXmlIdInfo(
            xmlid="base.view_partner_form",
            module="base",
            name="view_partner_form",
            model="ir.ui.view",
            location=loc,
            is_view=True,
        ),
    }
    meta = TargetIndexMetadata(
        community_root="/mock/odoo19",
        enterprise_root="/mock/enterprise19",
        is_complete_target=True,
    )
    data = TargetIndexData(
        metadata=meta,
        modules=modules,
        models=models,
        xmlids=xmlids,
        views=views,
    )
    return TargetSourceIndex(data)


# ---------------------------------------------------------------------------
# 1. Explicit User-Controlled Path Overrides
# ---------------------------------------------------------------------------

def test_merge_cli_overrides_paths():
    cfg = Config()
    merged = merge_cli_overrides(
        cfg,
        {
            "addons_paths": ["/custom/addons_a", "/custom/addons_b"],
            "community_path": "/user/odoo19",
            "enterprise_path": "/user/enterprise19",
            "from_version": 17,
            "to_version": 19,
        },
    )
    assert merged.project.addons_paths == ["/custom/addons_a", "/custom/addons_b"]
    assert merged.target.community_path == "/user/odoo19"
    assert merged.target.enterprise_path == "/user/enterprise19"
    assert merged.migration.from_version == 17
    assert merged.migration.to_version == 19


def test_cli_scan_and_fix_accept_explicit_paths(tmp_path: Path):
    custom_dir = tmp_path / "my_custom_addons"
    addon_dir = custom_dir / "partner_ext"
    addon_dir.mkdir(parents=True)
    (addon_dir / "__manifest__.py").write_text(
        "{'name': 'Partner Ext', 'version': '16.0.1.0.0', 'depends': ['base']}\n",
        encoding="utf-8",
    )

    # Scan using addons_paths
    res_scan = execute("scan", {"addons_paths": [str(custom_dir)], "from_version": 16, "to_version": 19})
    assert res_scan["exit_code"] == 0

    # Fix using addons_paths and safe + allow_dirty
    res_fix = execute(
        "fix",
        {
            "addons_paths": [str(custom_dir)],
            "from_version": 16,
            "to_version": 19,
            "safe": True,
            "allow_dirty": True,
        },
    )
    assert res_fix["exit_code"] == 0
    assert "'19.0.1.0.0'" in (addon_dir / "__manifest__.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 2. Cross-Custom-Addon Project Context Awareness
# ---------------------------------------------------------------------------

def test_cross_custom_addon_awareness_zero_false_blockers(
    tmp_path: Path,
    complete_rich_target_index: TargetSourceIndex,
):
    """
    When addon_b depends on addon_a, inherits a model from addon_a, and inherits a view from addon_a,
    scanning both together must produce ZERO missing dependency/model/view blockers.
    """
    addons_root = tmp_path / "custom_addons"

    # Addon A defines custom model and primary view
    addon_a = addons_root / "custom_core"
    (addon_a / "models").mkdir(parents=True)
    (addon_a / "views").mkdir(parents=True)
    (addon_a / "__manifest__.py").write_text(
        "{'name': 'Custom Core', 'version': '19.0.1.0.0', 'depends': ['base'], 'data': ['views/core_views.xml']}\n",
        encoding="utf-8",
    )
    (addon_a / "models" / "core_item.py").write_text(
        "from odoo import fields, models\n\n"
        "class CustomCoreItem(models.Model):\n"
        "    _name = 'custom.core.item'\n"
        "    name = fields.Char()\n",
        encoding="utf-8",
    )
    (addon_a / "views" / "core_views.xml").write_text(
        "<odoo>\n"
        "    <record id='view_custom_core_item_form' model='ir.ui.view'>\n"
        "        <field name='name'>custom.core.item.form</field>\n"
        "        <field name='model'>custom.core.item</field>\n"
        "        <field name='arch' type='xml'>\n"
        "            <form><sheet><field name='name'/></sheet></form>\n"
        "        </field>\n"
        "    </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )

    # Addon B depends on custom_core, inherits custom.core.item, and inherits custom_core.view_custom_core_item_form
    addon_b = addons_root / "custom_ext"
    (addon_b / "models").mkdir(parents=True)
    (addon_b / "views").mkdir(parents=True)
    (addon_b / "__manifest__.py").write_text(
        "{'name': 'Custom Ext', 'version': '19.0.1.0.0', 'depends': ['base', 'custom_core'], 'data': ['views/ext_views.xml']}\n",
        encoding="utf-8",
    )
    (addon_b / "models" / "ext_item.py").write_text(
        "from odoo import fields, models\n\n"
        "class CustomCoreItemExt(models.Model):\n"
        "    _inherit = 'custom.core.item'\n"
        "    code = fields.Char()\n",
        encoding="utf-8",
    )
    (addon_b / "views" / "ext_views.xml").write_text(
        "<odoo>\n"
        "    <record id='view_custom_core_item_form_inherit' model='ir.ui.view'>\n"
        "        <field name='name'>custom.core.item.form.inherit</field>\n"
        "        <field name='model'>custom.core.item</field>\n"
        "        <field name='inherit_id' ref='custom_core.view_custom_core_item_form'/>\n"
        "        <field name='arch' type='xml'>\n"
        "            <xpath expr=\"//field[@name='name']\" position='after'>\n"
        "                <field name='code'/>\n"
        "            </xpath>\n"
        "        </field>\n"
        "    </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )

    cfg = Config(
        project=ProjectConfig(addons_paths=[str(addons_root)]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )
    report, _ = run_migration_scan(cfg, target_index=complete_rich_target_index)
    assert len(report.findings) == 0


def test_partial_target_index_coverage_emits_warning_diagnostic(tmp_path: Path):
    addons_root = tmp_path / "addons"
    addon = addons_root / "sample"
    addon.mkdir(parents=True)
    (addon / "__manifest__.py").write_text(
        "{'name': 'Sample', 'version': '19.0.1.0.0', 'depends': ['base']}\n",
        encoding="utf-8",
    )
    meta = TargetIndexMetadata(
        community_root="/mock/odoo19",
        community_fingerprint="abc123fingerprint",
        enterprise_root=None,
        is_complete_target=False,
    )
    partial_idx = TargetSourceIndex(
        TargetIndexData(
            metadata=meta,
            modules={"base": TargetModuleInfo("base", SourceOrigin.COMMUNITY, "base/__manifest__.py")},
        )
    )
    cfg = Config(project=ProjectConfig(addons_paths=[str(addons_root)]))
    report, _ = run_migration_scan(cfg, target_index=partial_idx)
    codes = {d.get("code") if isinstance(d, dict) else d.code for d in report.diagnostics}
    assert "PARTIAL_TARGET_INDEX_COVERAGE" in codes


# ---------------------------------------------------------------------------
# 3. TargetSourceIndex-Backed Rules & New Odoo 17/18/19 Rules
# ---------------------------------------------------------------------------

def test_target_backed_rules_positive_and_negative(
    rule_engine: RuleEngine,
    complete_rich_target_index: TargetSourceIndex,
):
    # 1. XML19-VIEW-INHERIT-MISSING-001
    pos_inherit = (FIXTURES_DIR / "positive" / "xml_view_inherit_missing.xml").read_text(encoding="utf-8")
    obs = XmlScanner.scan_text(pos_inherit, "custom", "views/v.xml", "runtime")
    findings = rule_engine.evaluate(obs, complete_rich_target_index, 16, 19)
    assert any(f.rule_id == "XML19-VIEW-INHERIT-MISSING-001" for f in findings)

    neg_inherit = (FIXTURES_DIR / "negative" / "xml_view_inherit_valid.xml").read_text(encoding="utf-8")
    obs_neg = XmlScanner.scan_text(neg_inherit, "custom", "views/v.xml", "runtime")
    assert len(rule_engine.evaluate(obs_neg, complete_rich_target_index, 16, 19)) == 0

    # 2. XML19-VIEW-XPATH-BROKEN-001
    pos_xpath = (FIXTURES_DIR / "positive" / "xml_view_xpath_broken.xml").read_text(encoding="utf-8")
    obs_xp = XmlScanner.scan_text(pos_xpath, "custom", "views/v.xml", "runtime")
    findings_xp = rule_engine.evaluate(obs_xp, complete_rich_target_index, 16, 19)
    assert any(f.rule_id == "XML19-VIEW-XPATH-BROKEN-001" for f in findings_xp)

    # 3. PY19-MODEL-INHERIT-MISSING-001
    pos_model = FIXTURES_DIR / "positive" / "py_model_inherit_missing.py"
    obs_mod = PythonScanner.scan_file(pos_model, "custom", "runtime")
    findings_mod = rule_engine.evaluate(obs_mod, complete_rich_target_index, 16, 19)
    assert len([f for f in findings_mod if f.rule_id == "PY19-MODEL-INHERIT-MISSING-001"]) == 2

    neg_model = FIXTURES_DIR / "negative" / "py_model_inherit_valid.py"
    obs_mod_neg = PythonScanner.scan_file(neg_model, "custom", "runtime")
    assert len(rule_engine.evaluate(obs_mod_neg, complete_rich_target_index, 16, 19)) == 0


def test_new_structural_rules_positive(rule_engine: RuleEngine):
    xml_cases = [
        ("xml_act_window_tree_mode.xml", "XML18-ACT-VIEW-MODE-TREE-001"),
        ("xml_view_chatter_div.xml", "XML18-VIEW-CHATTER-001"),
        ("xml_search_group.xml", "XML19-SEARCH-GROUP-001"),
        ("xml_cron_numbercall.xml", "XML19-CRON-NUMBERCALL-001"),
        ("xml_kanban_box.xml", "XML19-KANBAN-BOX-001"),
    ]
    for fname, expected_rule_id in xml_cases:
        content = (FIXTURES_DIR / "positive" / fname).read_text(encoding="utf-8")
        obs = XmlScanner.scan_text(content, "custom", f"views/{fname}", "runtime")
        findings = rule_engine.evaluate(obs, None, 16, 19)
        assert any(f.rule_id == expected_rule_id for f in findings), f"Expected {expected_rule_id} in {fname}"

    py_cases = [
        ("py_act_window_tree_mode.py", "PY18-ACT-VIEW-MODE-TREE-001"),
        ("py_name_get.py", "PY17-ORM-NAME-GET-001"),
        ("py_sql_constraints.py", "PY19-ORM-SQL-CONSTRAINTS-001"),
    ]
    for fname, expected_rule_id in py_cases:
        obs = PythonScanner.scan_file(FIXTURES_DIR / "positive" / fname, "custom", "runtime")
        findings = rule_engine.evaluate(obs, None, 16, 19)
        assert any(f.rule_id == expected_rule_id for f in findings), f"Expected {expected_rule_id} in {fname}"


# ---------------------------------------------------------------------------
# 4. Safe Auto-Fixers End-to-End Verification
# ---------------------------------------------------------------------------

def test_all_new_safe_fixers_apply_and_clear_findings(tmp_path: Path, rule_engine: RuleEngine):
    fix_engine = FixEngine()

    # 1. MAN19-VERSION-PREFIX-001
    man_file = tmp_path / "__manifest__.py"
    man_file.write_text("{\n    'name': 'Test',\n    'version': '16.0.2.1.0',\n}\n", encoding="utf-8")
    man_obs = ManifestScanner.scan(eval(man_file.read_text()), "custom", str(man_file), "runtime")
    man_findings = rule_engine.evaluate(man_obs, None, 16, 19)
    res_man = fix_engine.apply(man_findings[0], allow_dirty=True)
    assert res_man.status == FixStatus.APPLIED
    assert "'19.0.2.1.0'" in man_file.read_text(encoding="utf-8")

    # 2. PY19-HTTP-ROUTE-JSON-001 & PY16-FIELD-PARAM-SELECT-001 & PY18-ACT-VIEW-MODE-TREE-001 & PY19-ORM-SQL-CONSTRAINTS-001
    py_file = tmp_path / "models.py"
    py_file.write_text(
        "from odoo import fields, http, models\n\n"
        "class MyModel(models.Model):\n"
        "    _name = 'my.model'\n"
        "    code = fields.Char(string='Code', select=True)\n"
        "    _sql_constraints = [('code_uniq', 'unique(code)', 'Code must be unique!')]\n\n"
        "    def action_open(self):\n"
        "        return {'type': 'ir.actions.act_window', 'view_mode': 'tree,form'}\n\n"
        "class MyCtrl(http.Controller):\n"
        "    @http.route('/my/url', type='json', auth='user')\n"
        "    def endpoint(self):\n"
        "        return {}\n",
        encoding="utf-8",
    )
    py_obs = PythonScanner.scan_file(py_file, "custom", "runtime")
    # Convert file_path on observations to full path
    py_obs_abs = [
        type(o)(o.kind, o.module, str(py_file), o.scope, o.data, o.span, o.context, o.certainty, o.scanner)
        for o in py_obs
    ]
    py_findings = rule_engine.evaluate(py_obs_abs, None, 16, 19)
    assert len(py_findings) == 4
    results, acc = fix_engine.run(py_findings, safe=True, allow_dirty=True)
    assert acc.patches_applied == 4
    fixed_py = py_file.read_text(encoding="utf-8")
    assert "index=True" in fixed_py
    assert "_code_uniq = models.Constraint('unique(code)', 'Code must be unique!')" in fixed_py
    assert "'view_mode': 'list,form'" in fixed_py
    assert "type='jsonrpc'" in fixed_py

    # 3. XML18-ACT-VIEW-MODE-TREE-001, XML17-VIEW-STATES-001, XML17-VIEW-ATTRS-001,
    #    XML18-VIEW-CHATTER-001, XML19-CRON-NUMBERCALL-001, XML19-SEARCH-GROUP-001, XML19-KANBAN-BOX-001
    xml_file = tmp_path / "views.xml"
    xml_file.write_text(
        "<?xml version='1.0' encoding='utf-8'?>\n"
        "<odoo>\n"
        "    <record id='act_test' model='ir.actions.act_window'>\n"
        "        <field name='name'>Test</field>\n"
        "        <field name='res_model'>res.partner</field>\n"
        "        <field name='view_mode'>tree,kanban,form</field>\n"
        "    </record>\n"
        "    <record id='view_test_form' model='ir.ui.view'>\n"
        "        <field name='name'>res.partner.form</field>\n"
        "        <field name='model'>res.partner</field>\n"
        "        <field name='arch' type='xml'>\n"
        "            <form>\n"
        "                <header>\n"
        "                    <button name='act_confirm' type='object' states='draft,sent'/>\n"
        "                </header>\n"
        "                <sheet>\n"
        "                    <field name='phone' attrs=\"{'invisible': ['|', '&amp;', ('is_company', '=', False), ('state', 'in', ('draft')), ('active', '=', False)], 'required': [('state', '=', 'open')]}\"/>\n"
        "                </sheet>\n"
        "                <div class=\"oe_chatter\">\n"
        "                    <field name=\"message_follower_ids\"/>\n"
        "                    <field name=\"message_ids\"/>\n"
        "                </div>\n"
        "            </form>\n"
        "        </field>\n"
        "    </record>\n"
        "    <record id='view_test_search' model='ir.ui.view'>\n"
        "        <field name='name'>res.partner.search</field>\n"
        "        <field name='model'>res.partner</field>\n"
        "        <field name='arch' type='xml'>\n"
        "            <search>\n"
        "                <group expand='0' string='Group By'>\n"
        "                    <filter name='group_company' context=\"{'group_by': 'company_id'}\"/>\n"
        "                </group>\n"
        "            </search>\n"
        "        </field>\n"
        "    </record>\n"
        "    <record id='view_test_kanban' model='ir.ui.view'>\n"
        "        <field name='name'>res.partner.kanban</field>\n"
        "        <field name='model'>res.partner</field>\n"
        "        <field name='arch' type='xml'>\n"
        "            <kanban>\n"
        "                <templates>\n"
        "                    <t t-name=\"kanban-box\">\n"
        "                        <div><field name=\"name\"/></div>\n"
        "                    </t>\n"
        "                </templates>\n"
        "            </kanban>\n"
        "        </field>\n"
        "    </record>\n"
        "    <record id='cron_test' model='ir.cron'>\n"
        "        <field name='name'>Test Cron</field>\n"
        "        <field name='interval_number'>1</field>\n"
        "        <field name='numbercall'>-1</field>\n"
        "    </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )
    xml_obs = XmlScanner.scan_text(xml_file.read_text(encoding="utf-8"), "custom", str(xml_file), "runtime")
    xml_findings = rule_engine.evaluate(xml_obs, None, 16, 19)
    assert len(xml_findings) == 7
    xml_results, xml_acc = fix_engine.run(xml_findings, safe=True, allow_dirty=True)
    assert xml_acc.patches_applied == 7
    fixed_xml = xml_file.read_text(encoding="utf-8")
    assert "<field name='view_mode'>list,kanban,form</field>" in fixed_xml
    assert "invisible=\"state not in ('draft', 'sent')\"" in fixed_xml
    assert "invisible=\"(is_company == False and state in ('draft',)) or active == False\" required=\"state == 'open'\"" in fixed_xml
    assert "<chatter/>" in fixed_xml
    assert "<group>" in fixed_xml and "expand=" not in fixed_xml
    assert "t-name=\"card\"" in fixed_xml
    assert "numbercall" not in fixed_xml


def test_target_verified_xpath_and_dependency_remaps(
    tmp_path: Path,
    rule_engine: RuleEngine,
    complete_rich_target_index: TargetSourceIndex,
):
    """Verify automatic remapping of merged dependencies, renamed parent views, and broken XPaths."""
    fix_engine = FixEngine(target_index=complete_rich_target_index)

    # 1. MAN19-DEP-MISSING-001: hr_contract deduplicated when hr is present
    man_file = tmp_path / "__manifest__.py"
    man_file.write_text(
        "{\n    'name': 'HR Test',\n    'version': '19.0.1.0.0',\n    'depends': [\n        'base',\n        'hr_contract',\n    ],\n}\n",
        encoding="utf-8",
    )
    # Add 'hr' to target index modules
    from odoo_migrator.target_index.models import SourceOrigin, TargetModuleInfo
    complete_rich_target_index.data.modules["hr"] = TargetModuleInfo(
        "hr", SourceOrigin.COMMUNITY, "hr/__manifest__.py"
    )
    man_obs = ManifestScanner.scan(eval(man_file.read_text()), "custom", str(man_file), "runtime")
    man_findings = rule_engine.evaluate(man_obs, complete_rich_target_index, 16, 19)
    assert len(man_findings) == 1
    res_man = fix_engine.apply(man_findings[0], allow_dirty=True)
    assert res_man.status == FixStatus.APPLIED
    assert "'hr'" in man_file.read_text(encoding="utf-8")
    assert "'hr_contract'" not in man_file.read_text(encoding="utf-8")

    # 2. XML19-VIEW-XPATH-BROKEN-001: simplify brittle container path when field exists in parent view
    xml_file = tmp_path / "partner_ext.xml"
    xml_file.write_text(
        "<odoo>\n"
        "    <record id='view_partner_ext' model='ir.ui.view'>\n"
        "        <field name='name'>res.partner.ext</field>\n"
        "        <field name='model'>res.partner</field>\n"
        "        <field name='inherit_id' ref='base.view_partner_form'/>\n"
        "        <field name='arch' type='xml'>\n"
        "            <xpath expr=\"//group[@id='old_header']/field[@name='email']\" position='after'>\n"
        "                <field name='phone'/>\n"
        "            </xpath>\n"
        "        </field>\n"
        "    </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )
    xml_obs = XmlScanner.scan_text(xml_file.read_text(encoding="utf-8"), "custom", str(xml_file), "runtime")
    xml_findings = rule_engine.evaluate(xml_obs, complete_rich_target_index, 16, 19)
    assert len(xml_findings) == 1
    res_xml = fix_engine.apply(xml_findings[0], allow_dirty=True)
    assert res_xml.status == FixStatus.APPLIED
    assert 'expr="//field[@name=\'email\']"' in xml_file.read_text(encoding="utf-8")


def test_complex_dynamic_attrs_skipped_ambiguous(tmp_path: Path, rule_engine: RuleEngine):
    """Complex attrs referencing dynamic symbols are blocked by FixEngine (SKIPPED_UNSAFE) and skipped as ambiguous by the rewriter."""
    from odoo_migrator.fixers.rewriters.xml_attrs_states import generate_xml_attrs_patch

    fix_engine = FixEngine()
    xml_file = tmp_path / "dynamic_attrs.xml"
    original = (
        "<odoo>\n"
        "    <record id='v1' model='ir.ui.view'>\n"
        "        <field name='arch' type='xml'>\n"
        "            <form>\n"
        "                <field name='user_id' attrs=\"{'invisible': [('user_id', '=', uid)]}\"/>\n"
        "            </form>\n"
        "        </field>\n"
        "    </record>\n"
        "</odoo>\n"
    )
    xml_file.write_text(original, encoding="utf-8")
    obs = XmlScanner.scan_text(original, "custom", str(xml_file), "runtime")
    findings = rule_engine.evaluate(obs, None, 16, 19)
    assert len(findings) == 1
    res = fix_engine.apply(findings[0], allow_dirty=True)
    assert res.status == FixStatus.SKIPPED_UNSAFE
    from odoo_migrator.rules.starter_rules import get_starter_rule_registry
    rule = get_starter_rule_registry().get("XML17-VIEW-ATTRS-001")
    rewriter_plan = generate_xml_attrs_patch(findings[0], rule, original, {})
    assert rewriter_plan.status == FixStatus.SKIPPED_AMBIGUOUS
    assert xml_file.read_text(encoding="utf-8") == original
