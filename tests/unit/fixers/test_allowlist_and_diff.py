"""Test suite verifying safe allowlist meta-invariant and byte-level source preservation."""

from pathlib import Path
import pytest

from odoo_migrator.domain.enums import FixPolicy, FixRisk
from odoo_migrator.fixers import SAFE_FIX_ALLOWLIST, get_default_fixer_registry
from odoo_migrator.fixers.engine import FixEngine
from odoo_migrator.rules.starter_rules import get_starter_rule_registry
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.enums import Impact, Confidence, Scope


def test_safe_allowlist_meta_invariant():
    """Prove production safe allowlist strictly matches SAFE_AUTO + MECHANICAL rules and FixerRegistry."""
    # Allowlist size invariant
    assert len(SAFE_FIX_ALLOWLIST) == 87
    assert "MAN19-DEP-COMODEL-001" not in SAFE_FIX_ALLOWLIST
    assert "XML18-VIEW-TREE-LIST-001" in SAFE_FIX_ALLOWLIST
    assert "XML18-VIEW-TYPE-TREE-001" in SAFE_FIX_ALLOWLIST
    assert "PY19-FIELD-PARAM-BOOL-STRING-001" in SAFE_FIX_ALLOWLIST

    # Production rule registry inspection
    rules = get_starter_rule_registry()
    safe_auto_rules = []
    mechanical_rules = []
    both_rules = []

    for rule in rules.all_rules():
        rule_id = rule.rule_id
        if rule.fix_policy == FixPolicy.SAFE_AUTO:
            safe_auto_rules.append(rule_id)
        if rule.fix_risk == FixRisk.MECHANICAL:
            mechanical_rules.append(rule_id)
        if rule.fix_policy == FixPolicy.SAFE_AUTO and rule.fix_risk == FixRisk.MECHANICAL:
            both_rules.append(rule_id)

    assert set(safe_auto_rules) == SAFE_FIX_ALLOWLIST
    assert set(both_rules) == SAFE_FIX_ALLOWLIST

    # Fixer registry matches allowlist
    fixer_reg = get_default_fixer_registry()
    assert set(fixer_reg.allowlisted_rule_ids()) == SAFE_FIX_ALLOWLIST


def test_byte_level_source_preservation(tmp_path: Path):
    """
    Prove byte-for-byte that ONLY the intended tag-name bytes ('tree' -> 'list') change.
    Source contains:
    - XML declaration
    - Comments
    - Irregular whitespace
    - Single quotes and double quotes
    - XPath //tree expression (must NOT be modified)
    - Text node containing 'tree' (must NOT be modified)
    - Multiple unrelated records
    - Final newline
    """
    xml_content = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!-- Top-level comment about tree views -->\n'
        '<odoo>\n'
        '    <!-- View with irregular whitespace and single quotes -->\n'
        '    <record id=\'view_partner_tree\' model=\'ir.ui.view\'>\n'
        '        <field name="name">res.partner.tree</field>\n'
        '        <field name="model">res.partner</field>\n'
        '        <field name="arch" type="xml">\n'
        '            <tree   string="Partners \'VIP\'"   editable=\'bottom\' >\n'
        '                <field name="name"/>\n'
        '                <!-- XPath query that must NOT be modified -->\n'
        '                <xpath expr="//tree/field[@name=\'phone\']" position="after">\n'
        '                    <field name="mobile"/>\n'
        '                </xpath>\n'
        '                <!-- Text node containing tree that must NOT be modified -->\n'
        '                <field name="notes">This tree belongs to a forest.</field>\n'
        '            </tree>\n'
        '        </field>\n'
    )
    # Part 2
    xml_content += (
        '    </record>\n'
        '    <!-- Unrelated record -->\n'
        '    <record id="unrelated_action" model="ir.actions.act_window">\n'
        '        <field name="name">Unrelated Action</field>\n'
        '    </record>\n'
        '</odoo>\n'
    )

    test_file = tmp_path / "complex_view.xml"
    test_file.write_text(xml_content, encoding="utf-8")
    original_bytes = test_file.read_bytes()

    finding = Finding(
        id="XML18:complex:9",
        rule_id="XML18-VIEW-TREE-LIST-001",
        file_path=str(test_file),
        start_line=9,
        end_line=9,
        fingerprint="fp_complex_9",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Legacy tree view",
        message="Legacy tree view element",
        suggestion="Rename to list",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )

    engine = FixEngine()
    result = engine.apply(finding, allow_dirty=True)
    assert result.changed is True

    fixed_bytes = test_file.read_bytes()
    assert len(fixed_bytes) == len(original_bytes)

    # Compute exact byte difference positions
    diff_indices = [i for i in range(len(original_bytes)) if original_bytes[i] != fixed_bytes[i]]

    # There should be exactly 8 byte differences:
    # 4 bytes for opening tag: 'tree' -> 'list'
    # 4 bytes for closing tag: 'tree' -> 'list'
    assert len(diff_indices) == 8

    # First group of 4 contiguous byte diffs
    open_diffs = diff_indices[:4]
    assert open_diffs == list(range(open_diffs[0], open_diffs[0] + 4))
    assert original_bytes[open_diffs[0]:open_diffs[0] + 4] == b"tree"
    assert fixed_bytes[open_diffs[0]:open_diffs[0] + 4] == b"list"

    # Second group of 4 contiguous byte diffs
    close_diffs = diff_indices[4:]
    assert close_diffs == list(range(close_diffs[0], close_diffs[0] + 4))
    assert original_bytes[close_diffs[0]:close_diffs[0] + 4] == b"tree"
    assert fixed_bytes[close_diffs[0]:close_diffs[0] + 4] == b"list"

    # Verify byte-for-byte non-tag content preservation:
    fixed_text = test_file.read_text(encoding="utf-8")
    assert '<?xml version="1.0" encoding="utf-8"?>' in fixed_text
    assert '<!-- Top-level comment about tree views -->' in fixed_text
    assert "res.partner.tree" in fixed_text
    assert '<list   string="Partners \'VIP\'"   editable=\'bottom\' >' in fixed_text
    assert '<xpath expr="//tree/field[@name=\'phone\']" position="after">' in fixed_text
    assert '<field name="notes">This tree belongs to a forest.</field>' in fixed_text
    assert '</list>' in fixed_text
    assert '<record id="unrelated_action" model="ir.actions.act_window">' in fixed_text
    assert fixed_text.endswith("</odoo>\n")
