"""Unit tests for Phase 6 CLI commands, fail-on policy, and exit semantics."""

import pytest
from pathlib import Path

from odoo_migrator.cli import compute_scan_exit_code, create_parser, main
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport


def _make_finding(impact: Impact, confidence: Confidence) -> Finding:
    return Finding.create(
        id="f1",
        rule_id="RULE-01",
        file_path="mod/file.py",
        start_line=1,
        end_line=1,
        structural_locator="loc",
        impact=impact,
        confidence=confidence,
        scope=Scope.RUNTIME,
        title="Title",
        message="Msg",
    )


# Exact approved fail-on truth table testing
@pytest.mark.parametrize(
    "findings, fail_on, expected_exit",
    [
        # 1. No findings
        ([], "confirmed", 0),
        ([], "high", 0),
        ([], "review", 0),
        # 2. Low finding
        ([_make_finding(Impact.COMPATIBILITY, Confidence.LOW)], "confirmed", 0),
        ([_make_finding(Impact.COMPATIBILITY, Confidence.LOW)], "high", 0),
        ([_make_finding(Impact.COMPATIBILITY, Confidence.LOW)], "review", 1),
        # 3. High review finding (Impact != BLOCKER)
        ([_make_finding(Impact.BEHAVIOR, Confidence.HIGH)], "confirmed", 0),
        ([_make_finding(Impact.BEHAVIOR, Confidence.HIGH)], "high", 1),
        ([_make_finding(Impact.BEHAVIOR, Confidence.HIGH)], "review", 1),
        # 4. Confirmed non-blocker finding (Confidence=CONFIRMED, Impact != BLOCKER)
        ([_make_finding(Impact.DEPRECATION, Confidence.CONFIRMED)], "confirmed", 0),
        ([_make_finding(Impact.DEPRECATION, Confidence.CONFIRMED)], "high", 1),
        ([_make_finding(Impact.DEPRECATION, Confidence.CONFIRMED)], "review", 1),
        # 5. Confirmed blocker (Confidence=CONFIRMED, Impact=BLOCKER)
        ([_make_finding(Impact.BLOCKER, Confidence.CONFIRMED)], "confirmed", 2),
        ([_make_finding(Impact.BLOCKER, Confidence.CONFIRMED)], "high", 2),
        ([_make_finding(Impact.BLOCKER, Confidence.CONFIRMED)], "review", 2),
    ],
)
def test_fail_on_truth_table(findings, fail_on, expected_exit):
    report = MigrationReport(findings=findings)
    exit_code = compute_scan_exit_code(report, fail_on=fail_on)
    assert exit_code == expected_exit


def test_cli_validate_syntax_clean(tmp_path):
    root = tmp_path / "addons"
    root.mkdir()
    mod = root / "clean_mod"
    mod.mkdir()
    (mod / "__manifest__.py").write_text("{'name': 'Clean', 'version': '19.0.1.0.0'}\n")
    (mod / "valid.py").write_text("x = 42\n")

    code = main(["validate", "--addons-path", str(root)])
    assert code == 0


def test_cli_validate_syntax_error(tmp_path):
    root = tmp_path / "addons"
    root.mkdir()
    mod = root / "broken_mod"
    mod.mkdir()
    (mod / "__manifest__.py").write_text("{'name': 'Broken', 'version': '16.0.1.0'}\n")
    (mod / "broken.py").write_text("def broken(\n")

    code = main(["validate", "--addons-path", str(root)])
    assert code == 4


def test_cli_validate_idempotence_clean(tmp_path):
    root = tmp_path / "addons"
    root.mkdir()
    mod = root / "clean_mod"
    mod.mkdir()
    (mod / "__manifest__.py").write_text("{'name': 'Clean', 'version': '19.0.1.0.0'}\n")
    # Clean list view (already migrated)
    (mod / "view.xml").write_text("<odoo><record id='v' model='ir.ui.view'><field name='arch' type='xml'><list string='T'/></field></record></odoo>")

    code = main(["validate", "--idempotence", "--addons-path", str(root)])
    assert code == 0


def test_cli_baseline_create_success(tmp_path):
    root = tmp_path / "addons"
    root.mkdir()
    mod = root / "custom_mod"
    mod.mkdir()
    (mod / "__manifest__.py").write_text("{'name': 'Custom', 'version': '16.0.1.0'}\n")

    baseline_out = tmp_path / "baseline.json"
    code = main([
        "baseline", "create",
        "--addons-path", str(root),
        "--output", str(baseline_out),
        "--reason", "Test baseline waiver",
    ])
    assert code == 0
    assert baseline_out.exists()


def test_cli_report_renders_legacy_fixture(capsys):
    fixture_path = "tests/fixtures/reports/phase1_legacy_v1_report.json"
    code = main(["report", "--input", fixture_path])
    assert code == 0


def test_cli_doctor_read_only(capsys):
    code = main(["doctor"])
    # Doctor runs read-only without modifying anything
    assert code in (0, 3)


def test_fail_on_parser_choices_strict():
    parser = create_parser()
    # Default is confirmed
    args = parser.parse_args(["scan", "--addons-path", "."])
    assert args.fail_on == "confirmed"

    # Valid choices
    for choice in ["confirmed", "high", "review"]:
        args = parser.parse_args(["scan", "--fail-on", choice, "--addons-path", "."])
        assert args.fail_on == choice

    # Invalid choices rejected with exit code 2
    for invalid in ["all", "none", "blocker", "invalid"]:
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(["scan", "--fail-on", invalid, "--addons-path", "."])
        assert exc_info.value.code == 2


def test_cli_scan_fail_on_e2e(tmp_path):
    root = tmp_path / "addons"
    root.mkdir()
    mod = root / "sample_mod"
    mod.mkdir()
    (mod / "__manifest__.py").write_text("{'name': 'Sample', 'version': '19.0.1.0'}\n")
    views_dir = mod / "views"
    views_dir.mkdir()
    # Tree view finding in views/ is runtime scope, non-blocker (COMPATIBILITY, CONFIRMED)
    (views_dir / "view.xml").write_text("<odoo><record id='v' model='ir.ui.view'><field name='arch' type='xml'><tree string='T'/></field></record></odoo>")

    # 1. default/confirmed: confirmed non-blocker does not fail -> exit 0
    assert main(["scan", "--addons-path", str(root)]) == 0
    assert main(["scan", "--fail-on", "confirmed", "--addons-path", str(root)]) == 0

    # 2. high: confirmed non-blocker fails with exit 1
    assert main(["scan", "--fail-on", "high", "--addons-path", str(root)]) == 1

    # 3. review: any active finding fails -> exit 1
    assert main(["scan", "--fail-on", "review", "--addons-path", str(root)]) == 1

    # Now add a confirmed runtime blocker in models/: PY16-DECO-API-ONE-001
    models_dir = mod / "models"
    models_dir.mkdir()
    (models_dir / "models.py").write_text("from odoo import api\n@api.one\ndef foo(self): pass\n")

    # Confirmed blocker causes exit 2 under all fail-on thresholds
    assert main(["scan", "--addons-path", str(root)]) == 2
    assert main(["scan", "--fail-on", "confirmed", "--addons-path", str(root)]) == 2
    assert main(["scan", "--fail-on", "high", "--addons-path", str(root)]) == 2
    assert main(["scan", "--fail-on", "review", "--addons-path", str(root)]) == 2


def test_cli_validate_target_index_failure(tmp_path, monkeypatch):
    root = tmp_path / "addons"
    root.mkdir()
    mod = root / "valid_mod"
    mod.mkdir()
    (mod / "__manifest__.py").write_text("{'name': 'Valid', 'version': '16.0.1.0'}\n")
    (mod / "valid.py").write_text("x = 1\n")

    # Config pointing to a target path without built cache
    cfg_file = tmp_path / "migrator.toml"
    cfg_file.write_text(f'''
[project]
addons_paths = ["{root}"]

[migration]
from_version = 16
to_version = 19

[target]
community_path = "{tmp_path}/dummy_community"
''')
    monkeypatch.chdir(tmp_path)
    # Cache missing -> exit 3
    code = main(["validate", "--config", str(cfg_file)])
    assert code == 3

    # Cache corrupted -> exit 3
    cache_dir = tmp_path / ".odoo-migrator" / "cache"
    cache_dir.mkdir(parents=True)
    (cache_dir / "target-v19-index.json").write_text("corrupted json {")
    code = main(["validate", "--config", str(cfg_file)])
    assert code == 3

