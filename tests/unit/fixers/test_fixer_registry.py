"""Tests for FixerRegistry, allowlist policy, and rule eligibility."""

import pytest

from odoo_migrator.domain.enums import FixPolicy, FixRisk
from odoo_migrator.fixers.models import FixStatus
from odoo_migrator.fixers.registry import FixerRegistry, SAFE_FIX_ALLOWLIST
from odoo_migrator.rules.registry import RuleLifecycle
from odoo_migrator.rules.starter_rules import STARTER_RULES, XML18_TREE_TO_LIST, get_starter_rule_registry


def test_safe_fix_allowlist_size_and_membership():
    """Phase 5 allowlist must initially contain EXACTLY XML18-VIEW-TREE-LIST-001."""
    assert len(SAFE_FIX_ALLOWLIST) == 1
    assert "XML18-VIEW-TREE-LIST-001" in SAFE_FIX_ALLOWLIST


def test_only_xml18_is_safe_auto_in_production_rules():
    """Meta-test: verify that exactly one production rule has fix_policy == SAFE_AUTO."""
    safe_auto_rules = [r for r in STARTER_RULES if r.fix_policy is FixPolicy.SAFE_AUTO]
    assert len(safe_auto_rules) == 1
    assert safe_auto_rules[0].rule_id == "XML18-VIEW-TREE-LIST-001"
    assert safe_auto_rules[0].fix_risk is FixRisk.MECHANICAL


def test_all_other_production_rules_are_manual():
    """All 11 other starter rules must remain FixPolicy.MANUAL."""
    manual_rules = [r for r in STARTER_RULES if r.fix_policy is FixPolicy.MANUAL]
    assert len(manual_rules) == 11
    assert "XML18-VIEW-TREE-LIST-001" not in {r.rule_id for r in manual_rules}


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
