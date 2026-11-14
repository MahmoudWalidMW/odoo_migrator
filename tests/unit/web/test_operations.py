"""CLI/web parity, selective fixes, immutable previews and report comparison."""
from pathlib import Path
import json
import subprocess
import pytest

from odoo_migrator.operations import execute, compare_reports
from odoo_migrator.web.worker import perform
from odoo_migrator.web.store import Store


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    addon = root / "addons" / "sample"
    addon.mkdir(parents=True)
    (addon / "__manifest__.py").write_text("{'name': 'Sample', 'version': '19.0.1.0.0'}")
    (addon / "views.xml").write_text("""<odoo>
<record id="v" model="ir.ui.view">
<field name="arch" type="xml">
<tree><field name="name"/></tree>
</field>
</record>
<record id="v2" model="ir.ui.view">
<field name="arch" type="xml">
<tree><field name="name"/></tree>
</field>
</record>
</odoo>
""")
    (addon / "models.py").write_text("""from odoo import fields, models
class Sample(models.Model):
    _name = 'sample'
    name = fields.Char(states={'done': [('readonly', True)]})
""")
    config = root / "odoo-migrator.toml"
    config.write_text('# keep this comment\n[project]\naddons_paths=["./addons"]\n')
    monkeypatch.chdir(root)
    return root, addon, {"config": str(config)}


def test_selective_preview_and_apply_exact_candidates(project):
    root, addon, options = project
    original = (addon / "models.py").read_bytes()
    options.update(files=[str(addon / "views.xml")], rules=["XML18-VIEW-TREE-LIST-001"])
    preview = execute("fix", {**options, "propose": True})
    assert len(preview["diffs"]) == 1
    assert preview["accounting"]["patches_proposed"] == 2
    assert (addon / "views.xml").read_text().count("<tree>") == 2
    applied = execute("fix", {**options, "safe": True, "allow_dirty": True})
    assert applied["accounting"]["patches_applied"] == 2
    assert (addon / "views.xml").read_text() == preview["diffs"][0]["after"]
    assert (addon / "models.py").read_bytes() == original


def test_clean_git_multiple_fixes_and_files(project):
    root, addon, options = project
    (addon / "other.xml").write_text((addon / "views.xml").read_text())
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-qm", "fixture"], check=True)
    applied = execute("fix", {**options, "safe": True, "rules": ["XML18-VIEW-TREE-LIST-001"]})
    assert applied["accounting"]["files_modified_count"] == 2
    assert applied["accounting"]["patches_applied"] == 4


def test_states_stay_manual(project):
    _, addon, options = project
    report = execute("scan", options)["report"]
    finding = next(f for f in report["findings"] if f["rule_id"] == "PY17-FIELD-PARAM-STATES-001")
    assert finding["fix_policy"] == "manual"
    before = (addon / "models.py").read_bytes()
    result = execute("fix", {**options, "safe": True, "allow_dirty": True, "rules": ["PY17-FIELD-PARAM-STATES-001"]})
    assert not result["diffs"]
    assert (addon / "models.py").read_bytes() == before


def test_stale_preview_is_rejected(project, tmp_path):
    root, addon, options = project
    store = Store(tmp_path / "data")
    run = store.put("runs", {"project_id": "p", "cwd": str(root), "command": "fix",
                            "state": "completed", "options": {**options, "propose": True}})
    store.save_result(run["id"], perform(store, run))
    path = addon / "views.xml"
    path.write_text(path.read_text()+"<!-- changed -->")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="Source changed"):
        perform(store, {**run, "preview_id": run["id"], "options": {**options, "safe": True, "allow_dirty": True}})
    assert path.read_bytes() == before


def test_apply_can_narrow_reviewed_preview_file_selection(project, tmp_path):
    root, addon, options = project
    store = Store(tmp_path / "data")
    preview_options = {**options, "propose": True}
    preview = store.put("runs", {
        "project_id": "p", "cwd": str(root), "command": "fix",
        "state": "completed", "options": preview_options,
    })
    preview_result = perform(store, preview)
    store.save_result(preview["id"], preview_result)
    selected_path = str(addon / "views.xml")
    apply_run = {**preview, "preview_id": preview["id"], "options": {
        **options, "safe": True, "allow_dirty": True, "files": [selected_path],
    }}

    result = perform(store, apply_run)

    assert result["accounting"]["files_modified_count"] == 1
    assert (addon / "views.xml").read_text() == preview_result["diffs"][0]["after"]
    assert (addon / "models.py").read_text().count("states=") == 1


def test_comparison_distinguishes_waivers_and_scope():
    common = {"migration": {"from":16,"to":19}, "config_fingerprint":"cfg",
              "rule_set_fingerprint":"rules", "target_index_fingerprint":"target"}
    left = {**common, "findings":[{"fingerprint":"a","status":"detected"},{"fingerprint":"b","status":"detected"}]}
    right = {**common, "findings":[{"fingerprint":"a","status":"waived"},{"fingerprint":"c","status":"detected"}]}
    result = compare_reports(left,right)
    assert result["compatible"]
    assert [f["fingerprint"] for f in result["resolved"]] == ["b"]
    assert len(result["waiver_changes"]) == 1
    assert not compare_reports(left,{**right,"config_fingerprint":"different"})["compatible"]
    assert not compare_reports(left,{**right,"target_index_fingerprint":None})["compatible"]


def test_multi_file_partial_failure_reports_exact_modified_files_and_exit_4(project, tmp_path, monkeypatch):
    """When file 1 succeeds and file 2 fails to write, report exact modified files, FAILED_WRITE, and exit 4."""
    import odoo_migrator.operations as ops

    root, addon, options = project
    views2 = addon / "views2.xml"
    views2.write_text(
        '<odoo><record id="v3" model="ir.ui.view"><field name="arch" type="xml">'
        '<tree><field name="name"/></tree></field></record></odoo>\n',
        encoding="utf-8",
    )
    real_atomic_write = ops.atomic_write_text
    views2_resolved = str(views2.resolve())

    def failing_write(path, content):
        if str(Path(path).resolve()) == views2_resolved:
            raise OSError("Simulated write failure")
        return real_atomic_write(path, content)

    monkeypatch.setattr(ops, "atomic_write_text", failing_write)

    store = Store(tmp_path / "runs")
    preview = store.put("runs", {
        "project_id": "p",
        "cwd": str(root),
        "command": "fix",
        "state": "completed",
        "options": {**options, "propose": True},
    })
    preview_result = perform(store, preview)
    store.save_result(preview["id"], preview_result)
    apply_run = {
        **preview,
        "preview_id": preview["id"],
        "options": {**options, "safe": True, "allow_dirty": True},
    }
    result = perform(store, apply_run)

    assert result["exit_code"] == 4
    assert result["accounting"]["files_modified_count"] == 1
    assert any(r["status"] == "failed_write" for r in result["results"])
    assert "rolled back" not in (result.get("summary") or "").lower()
