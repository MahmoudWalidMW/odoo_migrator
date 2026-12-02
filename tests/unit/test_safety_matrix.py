"""Unit tests for Phase 7 safety matrix and crash resistance."""

import os
from pathlib import Path
import pytest

from odoo_migrator.config import Config, ConfigError, MigrationConfig, ProjectConfig, TargetConfig
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.finding import Finding
from odoo_migrator.fixers import FixEngine, FixStatus
from odoo_migrator.fixers.atomic import atomic_write_text
from odoo_migrator.reporting.json_report import assert_safe_write_target
from odoo_migrator.rules.starter_rules import get_starter_rule_registry
from odoo_migrator.scanners.python import PythonScanner
from odoo_migrator.scanners.xml import XmlScanner
from odoo_migrator.target_index.builder import build_target_index
from odoo_migrator.target_index.cache import is_cache_valid
from odoo_migrator.target_index.models import IndexCoverage


def test_malformed_python_safety() -> None:
    """PythonScanner encounters syntax error: returns SOURCE_PARSE_ERROR observation, no crash."""
    malformed_code = "def invalid_syntax(:\n    pass\n"
    obs = PythonScanner.scan_text(malformed_code, module="broken_mod", file="models/broken.py")
    assert len(obs) >= 1
    assert any(o.kind == "SOURCE_PARSE_ERROR" for o in obs)


def test_malformed_xml_safety() -> None:
    """XmlScanner encounters unclosed XML: returns SOURCE_PARSE_ERROR observation, no crash."""
    malformed_xml = "<odoo><record id='test'><field name='name'>Unclosed"
    obs = XmlScanner.scan_text(malformed_xml, module="broken_mod", file="views/broken.xml")
    assert len(obs) >= 1
    assert any(o.kind == "SOURCE_PARSE_ERROR" for o in obs)


def test_readonly_file_safety(tmp_path: Path) -> None:
    """FixEngine encounters read-only file: returns FixStatus.FAILED_WRITE without unhandled crash."""
    test_file = tmp_path / "views.xml"
    valid_xml = (
        "<odoo>\n"
        "  <record id='test_view' model='ir.ui.view'>\n"
        "    <field name='name'>test.view</field>\n"
        "    <field name='model'>test.model</field>\n"
        "    <field name='arch' type='xml'>\n"
        "      <tree string='Tests'>\n"
        "        <field name='name'/>\n"
        "      </tree>\n"
        "    </field>\n"
        "  </record>\n"
        "</odoo>\n"
    )
    test_file.write_text(valid_xml, encoding="utf-8")
    test_file.chmod(0o444)  # Read-only

    # Make parent directory read-only so atomic tempfile in same dir fails
    tmp_path.chmod(0o555)

    registry = get_starter_rule_registry()
    engine = FixEngine(rule_registry=registry)

    finding = Finding.create(
        id="test_find_01",
        rule_id="XML18-VIEW-TREE-LIST-001",
        file_path=str(test_file),
        start_line=6,
        end_line=6,
        structural_locator="tree",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Use list instead of tree",
        message="Use <list> instead of <tree>",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )

    try:
        res = engine.apply(finding, allow_dirty=True)
        assert res.status == FixStatus.FAILED_WRITE
        assert "failed" in res.reason.lower() or "permission" in res.reason.lower()
    finally:
        # Restore permissions for cleanup
        tmp_path.chmod(0o777)
        test_file.chmod(0o666)


def test_atomic_write_preserves_destination_on_failure(tmp_path: Path) -> None:
    """Atomic write failure leaves the destination file in original state."""
    dest = tmp_path / "original.txt"
    dest.write_text("ORIGINAL CONTENT", encoding="utf-8")

    # Read-only dir to force tempfile failure
    tmp_path.chmod(0o555)

    try:
        with pytest.raises(OSError):
            atomic_write_text(dest, "CORRUPT NEW CONTENT")
    finally:
        tmp_path.chmod(0o777)

    assert dest.read_text(encoding="utf-8") == "ORIGINAL CONTENT"


def test_protected_source_tree_rejection() -> None:
    """Writing to protected Odoo 19 reference directories raises PermissionError."""
    protected_comm = Path("/opt/odoo_reference/odoo19/report.json")
    with pytest.raises(PermissionError, match="Writing into protected Odoo reference directory is strictly forbidden"):
        assert_safe_write_target(protected_comm)

    protected_ent = Path("/opt/odoo_reference/enterprise-19.0/report.json")
    with pytest.raises(PermissionError, match="Writing into protected Odoo reference directory is strictly forbidden"):
        assert_safe_write_target(protected_ent)


def test_invalid_config_validation() -> None:
    """Invalid configuration parameters are caught and reported cleanly."""
    cfg = Config(
        project=ProjectConfig(addons_paths=["/non/existent/path/for/sure"]),
        migration=MigrationConfig(from_version=19, to_version=16),  # Inverted versions
    )
    errors = cfg.validate()
    assert len(errors) >= 1
    assert any("version" in err.lower() or "addons" in err.lower() for err in errors)


def test_missing_enterprise_graceful_handling(tmp_path: Path) -> None:
    """Missing enterprise root is handled gracefully and sets COMMUNITY_ONLY coverage."""
    # Create a minimal community directory
    comm_dir = tmp_path / "community"
    comm_dir.mkdir()
    mod_dir = comm_dir / "base"
    mod_dir.mkdir()
    (mod_dir / "__manifest__.py").write_text("{'name': 'Base', 'version': '19.0.1.0.0'}", encoding="utf-8")

    idx = build_target_index(community_root=comm_dir, enterprise_root=None)
    assert idx.metadata.is_complete_target is False
    from odoo_migrator.target_index.cache import get_target_index_fingerprint
    _, coverage = get_target_index_fingerprint(idx)
    assert coverage == "community_only"
    assert "base" in idx.modules
    assert idx.metadata.enterprise_root is None


def test_stale_cache_detection(tmp_path: Path) -> None:
    """Corrupted or outdated cache files are correctly rejected as invalid."""
    cache_file = tmp_path / "cache.json"
    cache_file.write_text("{invalid json", encoding="utf-8")

    # Corrupted cache fails to load
    from odoo_migrator.target_index.cache import load_index_cache
    loaded = load_index_cache(cache_file)
    assert loaded is None

    # Stale fingerprint fails validity check
    from odoo_migrator.target_index.models import TargetIndexData, TargetIndexMetadata
    meta = TargetIndexMetadata(
        schema_version=1,
        target_version=19,
        community_root=str(tmp_path),
        community_fingerprint="old_fingerprint",
        enterprise_root=None,
        enterprise_fingerprint=None,
    )
    stale_data = TargetIndexData(metadata=meta)
    assert is_cache_valid(stale_data, community_fingerprint="new_fingerprint") is False
