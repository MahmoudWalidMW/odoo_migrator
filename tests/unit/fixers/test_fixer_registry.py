"""Tests for FixerRegistry, allowlist policy, and rule eligibility."""

from pathlib import Path
import pytest

from odoo_migrator.domain.enums import FixPolicy, FixRisk
from odoo_migrator.fixers.models import FixStatus
from odoo_migrator.fixers.registry import FixerRegistry, SAFE_FIX_ALLOWLIST
from odoo_migrator.rules.registry import RuleLifecycle
from odoo_migrator.rules.starter_rules import STARTER_RULES, XML18_TREE_TO_LIST, get_starter_rule_registry


def test_safe_fix_allowlist_size_and_membership():
    """Safe-fix allowlist contains the verified mechanical rules."""
    assert len(SAFE_FIX_ALLOWLIST) == 87
    assert "MAN19-DEP-COMODEL-001" not in SAFE_FIX_ALLOWLIST
    assert "XML18-VIEW-TREE-LIST-001" in SAFE_FIX_ALLOWLIST
    assert "XML18-VIEW-TYPE-TREE-001" in SAFE_FIX_ALLOWLIST
    assert "PY19-FIELD-PARAM-BOOL-STRING-001" in SAFE_FIX_ALLOWLIST
    assert "MAN19-VERSION-PREFIX-001" in SAFE_FIX_ALLOWLIST
    assert "XML18-ACT-VIEW-MODE-TREE-001" in SAFE_FIX_ALLOWLIST
    assert "PY18-ACT-VIEW-MODE-TREE-001" in SAFE_FIX_ALLOWLIST
    assert "PY19-HTTP-ROUTE-JSON-001" in SAFE_FIX_ALLOWLIST
    assert "PY16-FIELD-PARAM-SELECT-001" in SAFE_FIX_ALLOWLIST
    assert "XML17-VIEW-STATES-001" in SAFE_FIX_ALLOWLIST
    assert "XML17-VIEW-ATTRS-001" in SAFE_FIX_ALLOWLIST
    assert "XML18-VIEW-CHATTER-001" in SAFE_FIX_ALLOWLIST
    assert "XML19-CRON-NUMBERCALL-001" in SAFE_FIX_ALLOWLIST
    assert "XML19-SEARCH-GROUP-001" in SAFE_FIX_ALLOWLIST
    assert "XML19-KANBAN-BOX-001" in SAFE_FIX_ALLOWLIST
    assert "PY19-ORM-SQL-CONSTRAINTS-001" in SAFE_FIX_ALLOWLIST
    assert "MAN19-DEP-MISSING-001" in SAFE_FIX_ALLOWLIST
    assert "XML19-VIEW-XPATH-BROKEN-001" in SAFE_FIX_ALLOWLIST
    assert "XML19-VIEW-INHERIT-MISSING-001" in SAFE_FIX_ALLOWLIST
    assert "PY17-ORM-NAME-GET-001" in SAFE_FIX_ALLOWLIST
    assert "PY19-MODEL-INHERIT-MISSING-001" in SAFE_FIX_ALLOWLIST
    assert "PY19-IMPORT-OSV-001" in SAFE_FIX_ALLOWLIST
    assert "PY17-FIELD-PARAM-STATES-001" not in SAFE_FIX_ALLOWLIST
    assert "PY16-DECO-API-MULTI-001" in SAFE_FIX_ALLOWLIST
    assert "PY19-IMPORT-DECIMAL-PRECISION-001" in SAFE_FIX_ALLOWLIST


def test_only_allowlisted_rules_are_safe_auto_in_production_rules():
    """Meta-test: verify that only SAFE_FIX_ALLOWLIST rules have fix_policy == SAFE_AUTO."""
    safe_auto_rules = [r for r in STARTER_RULES if r.fix_policy is FixPolicy.SAFE_AUTO]
    assert len(safe_auto_rules) == 87
    assert {r.rule_id for r in safe_auto_rules} == SAFE_FIX_ALLOWLIST
    for r in safe_auto_rules:
        assert r.fix_risk is FixRisk.MECHANICAL


def test_all_other_production_rules_are_manual():
    """All non-allowlisted starter rules must remain FixPolicy.MANUAL."""
    manual_rules = [r for r in STARTER_RULES if r.fix_policy is FixPolicy.MANUAL]
    assert len(manual_rules) == 51
    assert not ({r.rule_id for r in manual_rules} & SAFE_FIX_ALLOWLIST)


def test_register_unallowlisted_rule_rejected():
    registry = FixerRegistry()
    with pytest.raises(ValueError, match="not permitted in the safe-fix allowlist"):
        registry.register("PY16-DECO-API-ONE-001", lambda f, r, c, ctx: None)


def test_check_eligibility_rejections():
    registry = FixerRegistry()
    registry.register("XML18-VIEW-TREE-LIST-001", lambda f, r, c, ctx: None)

    starter_reg = get_starter_rule_registry()

    # Manual rule rejected
    py_rule = starter_reg.get("PY16-DECO-API-ONE-001")
    res_py = registry.check_eligibility(py_rule)
    assert res_py is not None
    assert res_py.status == FixStatus.SKIPPED_UNSAFE
    assert "does not permit automated fixes" in res_py.reason

    # Allowlisted rule accepted
    xml_rule = starter_reg.get("XML18-VIEW-TREE-LIST-001")
    res_xml = registry.check_eligibility(xml_rule)
    assert res_xml is None


def test_man19_dep_comodel_is_manual_and_never_auto_mutates_depends(tmp_path: Path):
    """SAFE-01: MAN19-DEP-COMODEL-001 emits a MANUAL finding and never auto-adds dependencies."""
    from odoo_migrator.analysis import run_migration_scan
    from odoo_migrator.config import Config, MigrationConfig, ProjectConfig
    from odoo_migrator.fixers.engine import FixEngine
    from odoo_migrator.operations import execute

    addon = tmp_path / "custom_pos_addon"
    (addon / "models").mkdir(parents=True)
    manifest_text = (
        "{\n"
        "    'name': 'Custom POS Addon',\n"
        "    'version': '16.0.1.0.0',\n"
        "    'depends': ['base'],\n"
        "}\n"
    )
    (addon / "__manifest__.py").write_text(manifest_text, encoding="utf-8")
    (addon / "__init__.py").write_text("from . import models\n", encoding="utf-8")
    (addon / "models" / "__init__.py").write_text("from . import pos_ext\n", encoding="utf-8")
    (addon / "models" / "pos_ext.py").write_text(
        "from odoo import fields, models\n\n"
        "class PosExt(models.Model):\n"
        "    _name = 'custom.pos.ext'\n"
        "    pos_config_id = fields.Many2one('pos.config')\n",
        encoding="utf-8",
    )

    cfg = Config(
        project=ProjectConfig(addons_paths=[str(tmp_path)]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )
    report, _ = run_migration_scan(cfg)
    comodel_findings = [f for f in report.findings if f.rule_id == "MAN19-DEP-COMODEL-001"]
    assert len(comodel_findings) == 1
    finding = comodel_findings[0]
    assert finding.fix_policy is FixPolicy.MANUAL
    assert finding.fix_risk is FixRisk.SEMANTIC

    # Direct FixEngine propose must reject it without proposing any diff
    engine = FixEngine()
    res, plan = engine.propose(finding, original_content=manifest_text)
    assert plan is None
    assert res.status is FixStatus.SKIPPED_UNSAFE

    # Operation-level fix --propose and fix --safe must not touch depends (only MAN19-VERSION-PREFIX-001 may run)
    op_res = execute(
        "fix",
        {
            "addons_paths": [str(tmp_path)],
            "from_version": 16,
            "to_version": 19,
            "safe": True,
            "allow_dirty": True,
        },
    )
    assert op_res["exit_code"] == 0
    updated_manifest = (addon / "__manifest__.py").read_text(encoding="utf-8")
    assert "'19.0.1.0.0'" in updated_manifest
    assert "'point_of_sale'" not in updated_manifest
    assert "'depends': ['base']" in updated_manifest
