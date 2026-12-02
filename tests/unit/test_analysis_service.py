"""Unit tests for canonical shared migration scan service and duplicate module safety."""

import pytest
from odoo_migrator.analysis import DuplicateModuleError, run_migration_scan
from odoo_migrator.config import Config


def test_duplicate_module_names_raises_fatal_error(tmp_path):
    """When two configured addons roots contain the same module name, scan aborts immediately."""
    root1 = tmp_path / "root1"
    root2 = tmp_path / "root2"
    root1.mkdir()
    root2.mkdir()

    # Create module 'sale_custom' in root1
    mod1 = root1 / "sale_custom"
    mod1.mkdir()
    (mod1 / "__manifest__.py").write_text("{'name': 'Sale Custom', 'version': '16.0.1.0'}\n")

    # Create duplicate module 'sale_custom' in root2
    mod2 = root2 / "sale_custom"
    mod2.mkdir()
    (mod2 / "__manifest__.py").write_text("{'name': 'Sale Custom Duplicate', 'version': '16.0.1.0'}\n")

    cfg = Config()
    cfg.project.addons_paths = [str(root1), str(root2)]

    with pytest.raises(DuplicateModuleError) as excinfo:
        run_migration_scan(cfg)

    assert "sale_custom" in str(excinfo.value)
    assert "Duplicate module name(s) discovered" in str(excinfo.value)


def test_canonical_scan_runs_cleanly(tmp_path):
    """A valid single module produces report and discovery without errors."""
    root = tmp_path / "addons"
    root.mkdir()
    mod = root / "my_custom"
    mod.mkdir()
    (mod / "__manifest__.py").write_text("{'name': 'My Custom', 'version': '16.0.1.0'}\n")
    (mod / "models.py").write_text("class MyModel:\n    pass\n")

    cfg = Config()
    cfg.project.addons_paths = [str(root)]
    cfg.migration.from_version = 16
    cfg.migration.to_version = 19

    report, discovery = run_migration_scan(cfg)
    assert report.from_version == 16
    assert report.to_version == 19
    assert report.config_fingerprint != ""
    assert report.rule_set_fingerprint != ""
    assert "my_custom" in discovery.modules
