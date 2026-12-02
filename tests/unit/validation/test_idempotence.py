"""Unit tests for read-only idempotence validator."""

from pathlib import Path
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.finding import Finding
from odoo_migrator.validation.idempotence import check_idempotence


def test_idempotence_clean_when_zero_safe_patches_applicable():
    """Findings with manual/propose policies or non-allowlisted rules do not trigger idempotence failure."""
    f = Finding.create(
        id="f-manual",
        rule_id="PY19-MODEL-NOT-FOUND-001",
        file_path="mod/models.py",
        start_line=1,
        end_line=1,
        structural_locator="class X",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Manual Issue",
        message="Cannot fix automatically",
        fix_policy=FixPolicy.MANUAL,
    )
    issues = check_idempotence([f])
    assert len(issues) == 0


def test_idempotence_fails_when_safe_patch_is_applicable(tmp_path):
    """When an allowlisted safe-fix rule has applicable changes on disk, idempotence reports failure."""
    mod_dir = tmp_path / "mod_test"
    mod_dir.mkdir()
    view_file = mod_dir / "view.xml"
    # An un-migrated <tree> element:
    view_file.write_text("<record id='v' model='ir.ui.view'><field name='arch' type='xml'><tree string='Test'/></field></record>")

    f = Finding.create(
        id="f-tree",
        rule_id="XML18-VIEW-TREE-LIST-001",
        file_path="mod_test/view.xml",
        start_line=1,
        end_line=1,
        structural_locator="tree",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Tree view deprecated",
        message="Change tree to list",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )

    issues = check_idempotence([f], module_roots={"mod_test": mod_dir})
    assert len(issues) == 1
    assert issues[0].code == "IDEMPOTENCE_SAFE_PATCH_APPLICABLE"
    assert "<list string='Test'/>" in issues[0].context.get("diff", "")

    # Zero writes guaranteed: verify view_file still contains <tree
    assert "<tree string='Test'/>" in view_file.read_text()


def test_idempotence_passes_on_already_migrated_file(tmp_path):
    """When file is already migrated to <list>, no safe patch is applicable -> idempotence passes."""
    mod_dir = tmp_path / "mod_test"
    mod_dir.mkdir()
    view_file = mod_dir / "view.xml"
    view_file.write_text("<record id='v' model='ir.ui.view'><field name='arch' type='xml'><list string='Test'/></field></record>")

    f = Finding.create(
        id="f-tree",
        rule_id="XML18-VIEW-TREE-LIST-001",
        file_path="mod_test/view.xml",
        start_line=1,
        end_line=1,
        structural_locator="tree",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Tree view deprecated",
        message="Change tree to list",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )

    issues = check_idempotence([f], module_roots={"mod_test": mod_dir})
    assert len(issues) == 0
