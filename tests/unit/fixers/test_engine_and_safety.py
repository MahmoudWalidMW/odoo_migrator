"""Unit tests for FixEngine transactions, idempotence, atomic writes, and git safety."""

from pathlib import Path
import subprocess
import pytest

from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.fixers.models import FixStatus
from odoo_migrator.fixers.engine import FixEngine
from odoo_migrator.fixers.git import check_git_clean, _is_readonly_reference_tree
from odoo_migrator.rules.starter_rules import get_starter_rule_registry


@pytest.fixture
def fix_engine():
    return FixEngine()


def make_finding(file_path: str, line: int = 4) -> Finding:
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


def test_apply_atomic_success_and_idempotence(tmp_path: Path, fix_engine: FixEngine):
    xml_file = tmp_path / "partner_view.xml"
    content = (
        '<odoo>\n'
        '    <record id="view_partner_tree" model="ir.ui.view">\n'
        '        <field name="name">res.partner.tree</field>\n'
        '        <field name="arch" type="xml">\n'
        '            <tree string="Partners">\n'
        '                <field name="name"/>\n'
        '            </tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    xml_file.write_text(content, encoding="utf-8")
    finding = make_finding(str(xml_file), line=5)

    # First run: APPLIED, changed=True
    result1 = fix_engine.apply(finding, allow_dirty=True)
    assert result1.status == FixStatus.APPLIED
    assert result1.changed is True

    fixed_content = xml_file.read_text(encoding="utf-8")
    assert "<list string=\"Partners\">" in fixed_content
    assert "</list>" in fixed_content
    assert "<tree" not in fixed_content

    # Second run on same file/finding: SKIPPED_ALREADY_FIXED, changed=False
    result2 = fix_engine.apply(finding, allow_dirty=True)
    assert result2.status == FixStatus.SKIPPED_ALREADY_FIXED
    assert result2.changed is False

    # Third run: verify byte content remains strictly unchanged
    assert xml_file.read_text(encoding="utf-8") == fixed_content


def test_propose_mode_leaves_file_untouched(tmp_path: Path, fix_engine: FixEngine):
    xml_file = tmp_path / "view.xml"
    original = (
        '<odoo>\n'
        '    <record id="v1" model="ir.ui.view">\n'
        '        <field name="arch" type="xml">\n'
        '            <tree><field name="x"/></tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    xml_file.write_text(original, encoding="utf-8")
    finding = make_finding(str(xml_file), line=4)

    prop_res, plan = fix_engine.propose(finding)
    assert prop_res.status == FixStatus.APPLIED
    assert prop_res.diff is not None
    assert "-            <tree><field name=\"x\"/></tree>" in prop_res.diff
    assert "+            <list><field name=\"x\"/></list>" in prop_res.diff

    # Disk file MUST be untouched
    assert xml_file.read_text(encoding="utf-8") == original


def test_stale_finding_protection(tmp_path: Path, fix_engine: FixEngine):
    xml_file = tmp_path / "view.xml"
    content = (
        '<odoo>\n'
        '    <record id="v1" model="ir.ui.view">\n'
        '        <field name="arch" type="xml">\n'
        '            <tree><field name="a"/></tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    xml_file.write_text(content, encoding="utf-8")
    # Finding points to line 20, but content has only 7 lines
    finding = make_finding(str(xml_file), line=20)

    result = fix_engine.apply(finding, allow_dirty=True)
    assert result.status == FixStatus.SKIPPED_STALE
    assert result.changed is False
    assert xml_file.read_text(encoding="utf-8") == content


def test_git_clean_policy(tmp_path: Path):
    # Initialize a dummy git repository in tmp_path
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)

    test_file = tmp_path / "test.xml"
    test_file.write_text("<odoo/>", encoding="utf-8")

    # Uncommitted change in git repo -> dirty
    is_safe, reason = check_git_clean(test_file, allow_dirty=False)
    assert is_safe is False
    assert "uncommitted changes" in reason

    # With allow_dirty=True -> permitted
    is_safe_dirty, _ = check_git_clean(test_file, allow_dirty=True)
    assert is_safe_dirty is True


def test_readonly_reference_tree_protection():
    ref_path = "/home/mahmoudwalid/odoo_workspace/odoo_versions/v19/odoo19/odoo/addons/base/views/base.xml"
    assert _is_readonly_reference_tree(ref_path) is True
    is_safe, reason = check_git_clean(ref_path, allow_dirty=False)
    assert is_safe is False
    assert "read-only reference source tree" in reason


def test_multi_tree_views_in_one_file(tmp_path: Path, fix_engine: FixEngine):
    fixture_path = Path(__file__).parents[2] / "fixtures" / "positive" / "xml_multi_tree_views.xml"
    content = fixture_path.read_text(encoding="utf-8")
    target_file = tmp_path / "multi.xml"
    target_file.write_text(content, encoding="utf-8")

    from odoo_migrator.scanners.xml import XmlScanner
    from odoo_migrator.rules.starter_rules import (
        build_starter_evaluator_registry,
        get_starter_rule_registry,
    )
    from odoo_migrator.rules.engine import RuleEngine

    rules = get_starter_rule_registry()
    rule_engine = RuleEngine(rules, evaluators=build_starter_evaluator_registry())

    obs = XmlScanner.scan_text(content, "custom", str(target_file), "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    tree_findings = [f for f in findings if f.rule_id == "XML18-VIEW-TREE-LIST-001"]
    assert len(tree_findings) == 2

    # Batch apply
    results, acc = fix_engine.run(tree_findings, safe=True, allow_dirty=True)
    assert acc.findings_detected == 2
    assert acc.patches_applied == 2
    assert acc.files_modified_count == 1

    for res in results:
        assert res.status == FixStatus.APPLIED

    final_content = target_file.read_text(encoding="utf-8")
    assert "<list string=\"Partners First\">" in final_content
    assert "<list string=\"Partners Second\" editable=\"bottom\">" in final_content
    assert "<tree" not in final_content
