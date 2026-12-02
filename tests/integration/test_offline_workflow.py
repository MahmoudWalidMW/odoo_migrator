"""Integration tests for Phase 7 end-to-end offline migration workflow."""

import json
from pathlib import Path
import socket
import pytest

from odoo_migrator.operations import execute


@pytest.fixture(autouse=True)
def guard_offline_network():
    """Ensure zero network calls are attempted across the entire workflow."""
    orig_socket = socket.socket

    def guarded_socket(*args, **kwargs):
        raise RuntimeError("Network access strictly forbidden during offline workflow test")

    socket.socket = guarded_socket
    try:
        yield
    finally:
        socket.socket = orig_socket


def test_complete_offline_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Execute complete migration workflow in strict offline environment."""
    monkeypatch.chdir(tmp_path)

    # 1. Setup target Community tree
    comm_dir = tmp_path / "community"
    base_dir = comm_dir / "base"
    base_dir.mkdir(parents=True)
    (base_dir / "__manifest__.py").write_text("{'name': 'Base', 'version': '19.0.1.0.0'}", encoding="utf-8")

    # 2. Setup source addon
    addons_dir = tmp_path / "custom_addons"
    mod_dir = addons_dir / "workflow_mod"
    views_dir = mod_dir / "views"
    views_dir.mkdir(parents=True)

    (mod_dir / "__manifest__.py").write_text(
        "{'name': 'Workflow Mod', 'version': '16.0.1.0.0', 'depends': ['base'], 'data': ['views/view.xml']}",
        encoding="utf-8",
    )

    xml_content = (
        "<odoo>\n"
        "  <record id='workflow_view' model='ir.ui.view'>\n"
        "    <field name='name'>workflow.view</field>\n"
        "    <field name='model'>workflow.model</field>\n"
        "    <field name='arch' type='xml'>\n"
        "      <tree string='Workflow'>\n"
        "        <field name='name'/>\n"
        "      </tree>\n"
        "    </field>\n"
        "  </record>\n"
        "</odoo>\n"
    )
    (views_dir / "view.xml").write_text(xml_content, encoding="utf-8")

    # 3. Setup configuration file
    cfg_file = tmp_path / "odoo-migrator.toml"
    cache_file = tmp_path / ".odoo-migrator" / "cache" / "target-v19-index.json"
    report_file = tmp_path / "migration_report.json"

    cfg_content = (
        "[project]\n"
        "addons_paths = ['custom_addons']\n\n"
        "[migration]\n"
        "from_version = 16\n"
        "to_version = 19\n\n"
        "[target]\n"
        f"community_path = '{comm_dir.as_posix()}'\n"
    )
    cfg_file.write_text(cfg_content, encoding="utf-8")

    # Step 1: index
    res_index = execute(
        "index",
        {
            "config": str(cfg_file),
            "community_path": str(comm_dir),
            "cache_path": str(cache_file),
            "force": True,
        },
    )
    assert res_index["exit_code"] == 0
    assert cache_file.exists(), "Target index cache was not generated"

    # Step 2: scan (exit code 1 for review findings with fail_on="review")
    res_scan = execute(
        "scan",
        {
            "config": str(cfg_file),
            "output_file": str(report_file),
            "fail_on": "review",
        },
    )
    assert res_scan["exit_code"] == 1
    assert report_file.exists(), "Scan report was not written"

    report_data = json.loads(report_file.read_text(encoding="utf-8"))
    assert report_data["summary"]["safe_fixes_available"] >= 1
    assert any(f["rule_id"] == "XML18-VIEW-TREE-LIST-001" for f in report_data["findings"])

    # Step 3: fix --safe --allow-dirty
    res_fix = execute(
        "fix",
        {
            "safe": True,
            "allow_dirty": True,
            "config": str(cfg_file),
        },
    )
    assert res_fix["exit_code"] == 0

    # Verify transformed file content
    updated_xml = (views_dir / "view.xml").read_text(encoding="utf-8")
    assert "<list string='Workflow'>" in updated_xml
    assert "</list>" in updated_xml
    assert "<tree" not in updated_xml

    # Step 4: validate --idempotence
    res_val = execute(
        "validate",
        {
            "config": str(cfg_file),
            "idempotence": True,
        },
    )
    assert res_val["exit_code"] == 0

    # Step 5: report display
    res_rep = execute("report", {"input_file": str(report_file)})
    assert res_rep["exit_code"] == 0
