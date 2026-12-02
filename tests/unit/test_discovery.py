"""Unit tests for addon discovery module."""

from pathlib import Path
from odoo_migrator.discovery.addons import discover_addons


def test_discover_addons_single_path(tmp_path: Path):
    addons_dir = tmp_path / "custom_addons"
    addons_dir.mkdir()

    mod_a = addons_dir / "module_a"
    mod_a.mkdir()
    (mod_a / "__manifest__.py").write_text("{'name': 'Module A'}")

    mod_b = addons_dir / "module_b"
    mod_b.mkdir()
    (mod_b / "__manifest__.py").write_text("{'name': 'Module B'}")

    res = discover_addons([addons_dir])
    assert len(res.modules) == 2
    assert "module_a" in res.modules
    assert "module_b" in res.modules
    assert len(res.diagnostics) == 0


def test_discover_addons_multiple_paths(tmp_path: Path):
    addons_1 = tmp_path / "addons_1"
    addons_1.mkdir()
    mod_1 = addons_1 / "mod_1"
    mod_1.mkdir()
    (mod_1 / "__manifest__.py").write_text("{'name': 'Mod 1'}")

    addons_2 = tmp_path / "addons_2"
    addons_2.mkdir()
    mod_2 = addons_2 / "mod_2"
    mod_2.mkdir()
    (mod_2 / "__manifest__.py").write_text("{'name': 'Mod 2'}")

    res = discover_addons([addons_1, addons_2])
    assert len(res.modules) == 2
    assert "mod_1" in res.modules
    assert "mod_2" in res.modules
    assert len(res.diagnostics) == 0


def test_discover_addons_duplicate_module_names(tmp_path: Path):
    addons_1 = tmp_path / "addons_1"
    addons_1.mkdir()
    mod_dup_1 = addons_1 / "shared_mod"
    mod_dup_1.mkdir()
    (mod_dup_1 / "__manifest__.py").write_text("{'name': 'Shared Mod v1'}")

    addons_2 = tmp_path / "addons_2"
    addons_2.mkdir()
    mod_dup_2 = addons_2 / "shared_mod"
    mod_dup_2.mkdir()
    (mod_dup_2 / "__manifest__.py").write_text("{'name': 'Shared Mod v2'}")

    res = discover_addons([addons_1, addons_2])
    # Must not silently pick one
    assert "shared_mod" not in res.modules
    assert "shared_mod" in res.conflicts
    assert len(res.conflicts["shared_mod"]) == 2
    assert len(res.diagnostics) == 1
    assert res.diagnostics[0].code == "DUPLICATE_MODULE_NAME"


def test_discover_addons_invalid_directory(tmp_path: Path):
    non_existent = tmp_path / "does_not_exist"
    res = discover_addons([non_existent])
    assert len(res.modules) == 0
    assert len(res.diagnostics) == 1
    assert res.diagnostics[0].code == "ADDONS_PATH_NOT_FOUND"


def test_discover_addons_nested_non_addon_folders_ignored(tmp_path: Path):
    addons_dir = tmp_path / "addons"
    addons_dir.mkdir()

    # Valid addon
    valid_mod = addons_dir / "valid_addon"
    valid_mod.mkdir()
    (valid_mod / "__manifest__.py").write_text("{'name': 'Valid'}")

    # Subdirectory without manifest (e.g. docs or random folder)
    random_dir = addons_dir / "docs"
    random_dir.mkdir()
    (random_dir / "README.md").write_text("just docs")

    # Hidden directory
    hidden_dir = addons_dir / ".git"
    hidden_dir.mkdir()
    (hidden_dir / "config").write_text("git config")

    res = discover_addons([addons_dir])
    assert len(res.modules) == 1
    assert "valid_addon" in res.modules
    assert "docs" not in res.modules
    assert ".git" not in res.modules
    assert len(res.diagnostics) == 0
