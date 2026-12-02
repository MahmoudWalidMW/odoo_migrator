"""Test suite proving proposal mode zero-mutation and determinism guarantees."""

import os
from pathlib import Path
import pytest

from odoo_migrator.fixers.engine import FixEngine
from odoo_migrator.operations import execute
from odoo_migrator.rules.starter_rules import get_starter_rule_registry
from odoo_migrator.scanners import ScannerOrchestrator


def record_directory_state(directory: Path) -> dict[str, bytes]:
    """Capture snapshot of all files and their byte content."""
    state = {}
    for p in sorted(directory.rglob("*")):
        if p.is_file():
            state[str(p.relative_to(directory))] = p.read_bytes()
    return state


def test_proposal_mode_zero_mutation_and_determinism(tmp_path: Path):
    """Proposal mode runs multiple times, produces identical output, and mutates zero files."""
    addon_dir = tmp_path / "custom_addon"
    addon_dir.mkdir()
    (addon_dir / "__manifest__.py").write_text("{'name': 'custom_addon', 'data': ['views/test.xml']}", encoding="utf-8")
    views_dir = addon_dir / "views"
    views_dir.mkdir()
    view_file = views_dir / "test.xml"
    xml_content = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<odoo>\n'
        '    <record id="v1" model="ir.ui.view">\n'
        '        <field name="name">test.view</field>\n'
        '        <field name="arch" type="xml">\n'
        '            <tree string="Partners">\n'
        '                <field name="name"/>\n'
        '            </tree>\n'
        '        </field>\n'
        '    </record>\n'
        '</odoo>\n'
    )
    view_file.write_text(xml_content, encoding="utf-8")

    # Record full directory state before
    state_before = record_directory_state(addon_dir)

    # First proposal run
    res1 = execute("fix", {"propose": True, "addons_paths": [str(addon_dir)]})
    assert res1["exit_code"] == 0
    diffs1 = res1["diffs"]
    assert any("-            <tree string=\"Partners\">" in d["diff"] and "+            <list string=\"Partners\">" in d["diff"] for d in diffs1)

    # Directory state after run 1 MUST be strictly identical
    state_after1 = record_directory_state(addon_dir)
    assert state_before == state_after1

    # Second proposal run to verify output determinism
    res2 = execute("fix", {"propose": True, "addons_paths": [str(addon_dir)]})
    assert res2["exit_code"] == 0
    assert [d["diff"] for d in diffs1] == [d["diff"] for d in res2["diffs"]]

    # Directory state after run 2 MUST be strictly identical
    state_after2 = record_directory_state(addon_dir)
    assert state_before == state_after2

    # Verify no temp files or patch files were written into addon directory
    all_files = [p.name for p in addon_dir.rglob("*") if p.is_file()]
    assert set(all_files) == {"__manifest__.py", "test.xml"}
