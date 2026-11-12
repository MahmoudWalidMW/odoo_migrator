"""Tests for FixerRegistry, allowlist policy, and rule eligibility."""

import pytest

from odoo_migrator.domain.enums import FixPolicy, FixRisk
from odoo_migrator.fixers.models import FixStatus
from odoo_migrator.fixers.registry import FixerRegistry, SAFE_FIX_ALLOWLIST
from odoo_migrator.rules.registry import RuleLifecycle
from odoo_migrator.rules.starter_rules import STARTER_RULES, XML18_TREE_TO_LIST, get_starter_rule_registry


def test_safe_fix_allowlist_size_and_membership():
    """Safe-fix allowlist contains the verified mechanical rules."""
    assert len(SAFE_FIX_ALLOWLIST) == 54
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
    assert len(safe_auto_rules) == 54
    assert {r.rule_id for r in safe_auto_rules} == SAFE_FIX_ALLOWLIST
    for r in safe_auto_rules:
        assert r.fix_risk is FixRisk.MECHANICAL


def test_all_other_production_rules_are_manual():
    """All non-allowlisted starter rules must remain FixPolicy.MANUAL."""
    manual_rules = [r for r in STARTER_RULES if r.fix_policy is FixPolicy.MANUAL]
    assert len(manual_rules) == 21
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
