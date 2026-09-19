"""Unit tests for read-only syntax validation (Python, XML, Manifest)."""

import hashlib
from pathlib import Path

from odoo_migrator.discovery.addons import DiscoveredModule
from odoo_migrator.validation.syntax import (
    validate_manifest_path,
    validate_module_syntax,
    validate_project_syntax,
    validate_python_source,
    validate_xml_source,
)


def snapshot_directory(path: Path) -> dict[str, str]:
    """Capture file list and SHA-256 hashes of all files in a directory."""
    snapshot = {}
    for p in sorted(path.rglob("*")):
        if p.is_file():
            rel = p.relative_to(path).as_posix()
            content = p.read_bytes()
            snapshot[rel] = hashlib.sha256(content).hexdigest()
    return snapshot


def test_python_validation_valid():
    code = "def hello():\n    return 'world'\n"
    issues = validate_python_source(code, "test.py")
    assert len(issues) == 0


def test_python_validation_syntax_error():
    code = "def hello(\n"
    issues = validate_python_source(code, "test.py")
    assert len(issues) > 0
    assert issues[0].code in ("PY_SYNTAX_ERROR", "LIBCST_SYNTAX_ERROR")


def test_python_validation_read_only_snapshot(tmp_path):
    """Assert directory remains byte-for-byte and file-list identical before and after Python validation."""
    addon_dir = tmp_path / "sample_addon"
    addon_dir.mkdir()
    (addon_dir / "__manifest__.py").write_text("{'name': 'Sample', 'version': '16.0.1.0'}\n")
    py_file = addon_dir / "models.py"
    py_file.write_text("class TestModel:\n    pass\n")

    before_snapshot = snapshot_directory(addon_dir)

    mod = DiscoveredModule(
        name="sample_addon",
        path=addon_dir,
        manifest_path=addon_dir / "__manifest__.py",
        addons_path=tmp_path,
    )
    issues = validate_module_syntax(mod)
    assert len(issues) == 0

    after_snapshot = snapshot_directory(addon_dir)

    # Must be byte-for-byte identical: zero __pycache__, zero .pyc
    assert before_snapshot == after_snapshot
    assert not (addon_dir / "__pycache__").exists()
    assert len(list(addon_dir.rglob("*.pyc"))) == 0


def test_xml_validation_strict_valid():
    xml = "<odoo><record id='test' model='ir.ui.view'><field name='name'>Test</field></record></odoo>"
    issues = validate_xml_source(xml, "test.xml")
    assert len(issues) == 0


def test_xml_validation_strict_invalid():
    xml = "<odoo><record id='test' model='ir.ui.view'><unclosed></record></odoo>"
    issues = validate_xml_source(xml, "test.xml")
    assert len(issues) > 0
    assert issues[0].code == "XML_SYNTAX_ERROR"


def test_manifest_validation_valid(tmp_path):
    manifest = tmp_path / "__manifest__.py"
    manifest.write_text("{'name': 'Valid', 'version': '16.0.1.0.0', 'depends': ['base']}\n")
    issues = validate_manifest_path(manifest, "mod/__manifest__.py")
    assert len(issues) == 0


def test_manifest_validation_not_dict(tmp_path):
    manifest = tmp_path / "__manifest__.py"
    manifest.write_text("['not', 'a', 'dict']\n")
    issues = validate_manifest_path(manifest, "mod/__manifest__.py")
    assert any(i.code in ("MANIFEST_NOT_A_DICT", "MANIFEST_STATIC_EVAL_FAILED") for i in issues)


def test_project_validation_report(tmp_path):
    addon_dir = tmp_path / "valid_addon"
    addon_dir.mkdir()
    (addon_dir / "__manifest__.py").write_text("{'name': 'Valid', 'version': '16.0.1.0'}\n")
    (addon_dir / "valid.py").write_text("x = 1\n")
    (addon_dir / "valid.xml").write_text("<odoo/>\n")

    mod = DiscoveredModule(
        name="valid_addon",
        path=addon_dir,
        manifest_path=addon_dir / "__manifest__.py",
        addons_path=tmp_path,
    )
    report = validate_project_syntax([mod])
    assert report.passed is True
    assert report.summary["errors"] == 0
    assert report.summary["modules_checked"] == 1
