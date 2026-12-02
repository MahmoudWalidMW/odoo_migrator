"""Unit tests for atomic write safety, failure handling, and end-to-end determinism."""

import json
import os
from pathlib import Path
from unittest.mock import patch
import pytest

from odoo_migrator.baseline.models import BaselineEntry, BaselineFile
from odoo_migrator.baseline.service import write_baseline_file
from odoo_migrator.config import Config
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.operations import execute
from odoo_migrator.reporting.json_report import (
    assert_safe_write_target,
    read_json_report,
    serialize_report_to_json,
    write_json_report,
)


def _make_report() -> MigrationReport:
    f = Finding.create(
        id="f1",
        rule_id="XML18-VIEW-TREE-LIST-001",
        file_path="mod/view.xml",
        start_line=5,
        end_line=5,
        structural_locator="<tree>",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Tree to list",
        message="Rename tree to list",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )
    rep = MigrationReport(from_version=16, to_version=19, findings=[f])
    rep.config_fingerprint = "cfg_test_123"
    rep.rule_set_fingerprint = "rule_test_456"
    rep.target_index_fingerprint = "target_test_789"
    rep.target_index_coverage = "community_only"
    return rep


def test_atomic_write_json_report_success(tmp_path: Path):
    rep = _make_report()
    out = tmp_path / "report.json"
    written = write_json_report(rep, out)

    assert written == out
    assert out.exists()
    # Check that no temporary files remain in directory
    files = list(tmp_path.iterdir())
    assert files == [out]

    content = out.read_text(encoding="utf-8")
    data = json.loads(content)
    assert data["config_fingerprint"] == "cfg_test_123"


def test_atomic_write_json_report_on_write_failure(tmp_path: Path):
    rep = _make_report()
    out = tmp_path / "report.json"
    out.write_text('{"existing": true}', encoding="utf-8")

    # Simulate write error
    with patch("os.fdopen", side_effect=IOError("Simulated disk error")):
        with pytest.raises(IOError):
            write_json_report(rep, out)

    # Existing destination remains untouched
    assert out.read_text(encoding="utf-8") == '{"existing": true}'
    # No dangling temp files
    remaining = [p for p in tmp_path.iterdir() if p.name.startswith(".report.json.tmp_")]
    assert remaining == []


def test_atomic_write_json_report_on_replace_failure(tmp_path: Path):
    rep = _make_report()
    out = tmp_path / "report.json"
    out.write_text('{"existing": true}', encoding="utf-8")

    # Simulate replace error
    with patch("os.replace", side_effect=OSError("Simulated replace error")):
        with pytest.raises(OSError):
            write_json_report(rep, out)

    # Existing destination remains untouched
    assert out.read_text(encoding="utf-8") == '{"existing": true}'
    # No dangling temp files
    remaining = [p for p in tmp_path.iterdir() if p.name.startswith(".report.json.tmp_")]
    assert remaining == []


def test_atomic_write_baseline_on_replace_failure(tmp_path: Path):
    bf = BaselineFile(
        source_version=16,
        target_version=19,
        config_fingerprint="cfg_a",
        rule_set_fingerprint="rule_a",
        entries=(
            BaselineEntry(
                fingerprint="fp1",
                rule_id="R1",
                file_path="a.py",
                impact="compatibility",
                confidence="high",
                reason="Reviewed waiver",
            ),
        ),
    )
    out = tmp_path / "baseline.json"
    out.write_text('{"existing": "baseline"}', encoding="utf-8")

    with patch("os.replace", side_effect=OSError("Simulated baseline replace error")):
        with pytest.raises(OSError):
            write_baseline_file(bf, out)

    # Existing file untouched
    assert out.read_text(encoding="utf-8") == '{"existing": "baseline"}'
    # No dangling temp files
    remaining = [p for p in tmp_path.iterdir() if p.name.startswith(".baseline.json.tmp_")]
    assert remaining == []


def test_end_to_end_json_report_determinism(tmp_path: Path):
    """
    Scanning identical project state twice generates exact byte-for-byte identical JSON reports.
    Covers: findings, evidence, target_context, diagnostics, summary, baseline_info, target coverage, fingerprints.
    """
    addons_dir = tmp_path / "addons"
    addons_dir.mkdir()
    mod = addons_dir / "mod_a"
    mod.mkdir()
    (mod / "__manifest__.py").write_text("{'name': 'mod_a', 'version': '16.0.1.0'}\n", encoding="utf-8")
    (mod / "views.xml").write_text("<record id='v' model='ir.ui.view'><field name='arch' type='xml'><tree/></field></record>\n", encoding="utf-8")

    cfg = Config.default()
    cfg.project.addons_paths = [str(addons_dir)]
    cfg.migration.from_version = 16
    cfg.migration.to_version = 19

    from odoo_migrator.analysis import run_migration_scan
    rep1, _ = run_migration_scan(cfg)
    rep2, _ = run_migration_scan(cfg)

    json1 = serialize_report_to_json(rep1)
    json2 = serialize_report_to_json(rep2)

    assert json1 == json2
    assert isinstance(json1, str)
    assert len(json1) > 0


def test_report_legacy_fixture_and_malformed(tmp_path: Path):
    # 1. Valid Phase 1 schema-v1 report renders successfully without target rebuild or source mutation
    fixture_path = "tests/fixtures/reports/phase1_legacy_v1_report.json"
    res = execute("report", {"input_file": fixture_path})
    assert res["exit_code"] == 0

    # 2. Non-existent report file -> raises ValueError / FileNotFoundError
    with pytest.raises((FileNotFoundError, ValueError)):
        read_json_report(tmp_path / "does_not_exist.json")

    # 3. Malformed JSON file -> raises ValueError
    bad_json = tmp_path / "corrupt.json"
    bad_json.write_text("{bad json not valid", encoding="utf-8")
    with pytest.raises(ValueError):
        read_json_report(bad_json)
