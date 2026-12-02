"""Unit tests for target manifest and asset indexer."""

from pathlib import Path
from odoo_migrator.target_index.manifest_indexer import (
    find_target_modules,
    index_target_modules,
)
from odoo_migrator.target_index.models import SourceOrigin


def test_find_target_modules(tmp_path: Path):
    c_root = tmp_path / "community"
    c_root.mkdir()
    addons_dir = c_root / "addons"
    addons_dir.mkdir()
    mod_a = addons_dir / "module_a"
    mod_a.mkdir()
    (mod_a / "__manifest__.py").write_text("{'name': 'Module A'}")

    odoo_addons = c_root / "odoo" / "addons"
    odoo_addons.mkdir(parents=True)
    mod_base = odoo_addons / "base"
    mod_base.mkdir()
    (mod_base / "__manifest__.py").write_text("{'name': 'Base'}")

    found = find_target_modules(c_root)
    assert "module_a" in found
    assert "base" in found


def test_index_target_modules_preserves_all_duplicate_providers(tmp_path: Path):
    c_root = tmp_path / "community"
    c_root.mkdir()
    c_mod = c_root / "addons" / "common_mod"
    c_mod.mkdir(parents=True)
    (c_mod / "__manifest__.py").write_text("""{
        'name': 'Common Mod (Community)',
        'depends': ['base'],
        'assets': {
            'web.assets_backend': ['common_mod/static/src/js/main.js']
        }
    }""")

    e_root = tmp_path / "enterprise"
    e_root.mkdir()
    e_mod = e_root / "common_mod"
    e_mod.mkdir()
    (e_mod / "__manifest__.py").write_text("""{
        'name': 'Common Mod (Enterprise)',
        'depends': ['base', 'web_enterprise'],
        'assets': {
            'web.assets_backend': ['common_mod/static/src/js/enterprise.js']
        }
    }""")

    # Test 1: Configured priority Enterprise > Community
    (
        modules,
        all_providers,
        assets,
        deps,
        diagnostics,
    ) = index_target_modules(
        c_root,
        e_root,
        source_priority=[SourceOrigin.ENTERPRISE, SourceOrigin.COMMUNITY],
    )

    # Both providers preserved
    assert len(all_providers["common_mod"]) == 2
    origins = [p.origin for p in all_providers["common_mod"]]
    assert SourceOrigin.COMMUNITY in origins
    assert SourceOrigin.ENTERPRISE in origins

    # Canonical selection matches requested priority
    assert modules["common_mod"].origin == SourceOrigin.ENTERPRISE

    # Diagnostic emitted
    dup_diags = [d for d in diagnostics if d["code"] == "DUPLICATE_TARGET_MODULE"]
    assert len(dup_diags) == 1
    assert dup_diags[0]["module"] == "common_mod"

    # Test 2: Configured priority Community > Enterprise
    (
        modules_c_first,
        all_providers_c_first,
        _,
        _,
        _,
    ) = index_target_modules(
        c_root,
        e_root,
        source_priority=[SourceOrigin.COMMUNITY, SourceOrigin.ENTERPRISE],
    )

    # Both providers still preserved
    assert len(all_providers_c_first["common_mod"]) == 2
    # Canonical selection changes to Community
    assert modules_c_first["common_mod"].origin == SourceOrigin.COMMUNITY
