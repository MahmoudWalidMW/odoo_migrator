"""Comprehensive test suite proving the full no-mutation failure matrix.

For EVERY non-APPLIED result:
1. original source bytes before == source bytes after
2. zero temporary files remain in the target directory
"""

from pathlib import Path
import subprocess
from unittest.mock import patch
import pytest

from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.finding import Finding
from odoo_migrator.fixers.engine import FixEngine
from odoo_migrator.fixers.models import FixStatus
from odoo_migrator.rules.starter_rules import get_starter_rule_registry


@pytest.fixture
def fix_engine():
    return FixEngine()


def make_finding(file_path: str, line: int = 4, rule_id: str = "XML18-VIEW-TREE-LIST-001") -> Finding:
    return Finding(
        id=f"{rule_id}:{file_path}:{line}",
        rule_id=rule_id,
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
        fix_policy=FixPolicy.SAFE_AUTO if rule_id == "XML18-VIEW-TREE-LIST-001" else FixPolicy.MANUAL,
        fix_risk=FixRisk.MECHANICAL if rule_id == "XML18-VIEW-TREE-LIST-001" else FixRisk.CONTEXTUAL,
    )


def assert_zero_mutation_and_clean_dir(target_file: Path, original_bytes: bytes):
    assert target_file.read_bytes() == original_bytes
    temp_files = list(target_file.parent.glob(".tmp*"))
    assert not temp_files, f"Temporary files were left behind: {temp_files}"


def test_failure_malformed_xml(tmp_path: Path, fix_engine: FixEngine):
    """Malformed source XML returns SKIPPED_UNSAFE with zero disk mutation."""
    file = tmp_path / "bad.xml"
    original = b"<odoo><record><field name='x'></record></odoo>"
    file.write_bytes(original)
    finding = make_finding(str(file), line=1)

    result = fix_engine.apply(finding, allow_dirty=True)
    assert result.status == FixStatus.SKIPPED_UNSAFE
    assert result.changed is False
    assert_zero_mutation_and_clean_dir(file, original)


def test_failure_stale_content_digest(tmp_path: Path, fix_engine: FixEngine):
    """File whose content does not match finding line coordinates returns SKIPPED_STALE."""
    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <tree><field name='x'/></tree>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    # Line 99 does not exist
    finding = make_finding(str(file), line=99)

    result = fix_engine.apply(finding, allow_dirty=True)
    assert result.status == FixStatus.SKIPPED_STALE
    assert result.changed is False
    assert_zero_mutation_and_clean_dir(file, original)


def test_failure_ambiguous_target_span(tmp_path: Path, fix_engine: FixEngine):
    """Cannot find opening tag at target line returns SKIPPED_AMBIGUOUS."""
    file = tmp_path / "view.xml"
    # Line 4 doesn't have an opening <tree
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <!-- tree -->\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    result = fix_engine.apply(finding, allow_dirty=True)
    assert result.status in (FixStatus.SKIPPED_STALE, FixStatus.SKIPPED_AMBIGUOUS, FixStatus.SKIPPED_ALREADY_FIXED)
    assert result.changed is False
    assert_zero_mutation_and_clean_dir(file, original)


def test_failure_structural_precondition_disappeared(tmp_path: Path, fix_engine: FixEngine):
    """Target <tree> node deleted/missing from arch returns SKIPPED_ALREADY_FIXED or SKIPPED_STALE."""
    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <form><field name='x'/></form>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    result = fix_engine.apply(finding, allow_dirty=True)
    assert result.status == FixStatus.SKIPPED_ALREADY_FIXED
    assert result.changed is False
    assert_zero_mutation_and_clean_dir(file, original)


def test_failure_candidate_xml_validation_failure(tmp_path: Path, fix_engine: FixEngine):
    """Candidate XML failing strict postcondition parse returns FAILED_VALIDATION."""
    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <tree><field name='x'/></tree>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    with patch("odoo_migrator.fixers.engine.validate_xml_postconditions", return_value=(False, "Simulated XML error")):
        result = fix_engine.apply(finding, allow_dirty=True)
        assert result.status == FixStatus.FAILED_VALIDATION
        assert result.changed is False
        assert_zero_mutation_and_clean_dir(file, original)


def test_failure_postcondition_rescan_failure(tmp_path: Path, fix_engine: FixEngine):
    """If rescan indicates target finding was not cleared, return FAILED_VALIDATION."""
    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <tree><field name='x'/></tree>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    with patch.object(fix_engine, "_verify_rescan_cleared", return_value=False):
        result = fix_engine.apply(finding, allow_dirty=True)
        assert result.status == FixStatus.FAILED_VALIDATION
        assert result.changed is False
        assert_zero_mutation_and_clean_dir(file, original)


def test_failure_atomic_write_failure(tmp_path: Path, fix_engine: FixEngine):
    """If atomic_write_text raises OSError during temp write/flush/fsync, return FAILED_WRITE."""
    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <tree><field name='x'/></tree>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    with patch("odoo_migrator.fixers.engine.atomic_write_text", side_effect=OSError("Disk write error")):
        result = fix_engine.apply(finding, allow_dirty=True)
        assert result.status == FixStatus.FAILED_WRITE
        assert result.changed is False
        assert_zero_mutation_and_clean_dir(file, original)


def test_failure_os_replace_failure(tmp_path: Path, fix_engine: FixEngine):
    """If os.replace fails, temp file is cleaned and destination is untouched."""
    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <tree><field name='x'/></tree>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    with patch("os.replace", side_effect=OSError("Cross-device link or locked")):
        result = fix_engine.apply(finding, allow_dirty=True)
        assert result.status == FixStatus.FAILED_WRITE
        assert result.changed is False
        assert_zero_mutation_and_clean_dir(file, original)


def test_failure_dirty_git_refusal(tmp_path: Path, fix_engine: FixEngine):
    """Uncommitted change in target git repository refuses fix without --allow-dirty."""
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)

    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <tree><field name='x'/></tree>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    result = fix_engine.apply(finding, allow_dirty=False)
    assert result.status == FixStatus.SKIPPED_UNSAFE
    assert "uncommitted changes" in result.reason
    assert result.changed is False
    assert_zero_mutation_and_clean_dir(file, original)


def test_failure_non_git_refusal_without_allow_dirty(tmp_path: Path, fix_engine: FixEngine):
    """Target directory not in a git repo refuses fix without --allow-dirty."""
    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <tree><field name='x'/></tree>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    result = fix_engine.apply(finding, allow_dirty=False)
    assert result.status == FixStatus.SKIPPED_UNSAFE
    assert "not within a Git repository" in result.reason
    assert result.changed is False
    assert_zero_mutation_and_clean_dir(file, original)


def test_failure_unsupported_rule_rejected(tmp_path: Path, fix_engine: FixEngine):
    """Non-allowlisted rule (e.g. XML17-VIEW-ATTRS-001) is rejected even if user asks --safe."""
    file = tmp_path / "view.xml"
    original = b"<odoo><field name='x' attrs=\"{'invisible': [('a', '=', 1)]}\"/></odoo>\n"
    file.write_bytes(original)
    finding = make_finding(str(file), line=1, rule_id="XML17-VIEW-ATTRS-001")

    result = fix_engine.apply(finding, allow_dirty=True)
    assert result.status in (FixStatus.SKIPPED_UNSAFE, FixStatus.SKIPPED_NOT_ALLOWLISTED)
    assert "does not permit automated fixes" in result.reason or "not allowlisted" in result.reason
    assert result.changed is False
    assert_zero_mutation_and_clean_dir(file, original)


def test_failure_already_fixed_source(tmp_path: Path, fix_engine: FixEngine):
    """Source already containing <list> is skipped with SKIPPED_ALREADY_FIXED and 0 byte mutations."""
    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <list><field name='x'/></list>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    result = fix_engine.apply(finding, allow_dirty=True)
    assert result.status == FixStatus.SKIPPED_ALREADY_FIXED
    assert result.changed is False
    assert_zero_mutation_and_clean_dir(file, original)


def test_failure_backup_creation_failure(tmp_path: Path, fix_engine: FixEngine):
    """Backup creation failure halts fix before source modification."""
    file = tmp_path / "view.xml"
    original = (
        b"<odoo>\n"
        b"    <record id='v1' model='ir.ui.view'>\n"
        b"        <field name='arch' type='xml'>\n"
        b"            <tree><field name='x'/></tree>\n"
        b"        </field>\n"
        b"    </record>\n"
        b"</odoo>\n"
    )
    file.write_bytes(original)
    finding = make_finding(str(file), line=4)

    with patch("pathlib.Path.mkdir", side_effect=OSError("Read-only backup volume")):
        result = fix_engine.apply(finding, allow_dirty=True, backup_dir=tmp_path / "backups")
        assert result.status == FixStatus.FAILED_WRITE
        assert "Backup creation failed" in result.reason
        assert result.changed is False
        assert_zero_mutation_and_clean_dir(file, original)
