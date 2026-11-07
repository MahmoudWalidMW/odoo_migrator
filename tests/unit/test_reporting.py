"""Unit tests for deterministic reporting module."""

from pathlib import Path
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.reporting.console import render_console_report
from odoo_migrator.reporting.json_report import (
    read_json_report,
    serialize_report_to_json,
    write_json_report,
)


def create_sample_findings() -> list[Finding]:
    # Intentionally created out of sort order
    f_deprecation = Finding.create(
        id="f-dep",
        rule_id="RULE-DEP",
        file_path="module_b/models/res_partner.py",
        start_line=25,
        end_line=25,
        structural_locator="def old_method",
        impact=Impact.DEPRECATION,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Deprecated method",
        message="Use new_method instead",
    )
    f_blocker_high = Finding.create(
        id="f-blk-high",
        rule_id="RULE-BLK-02",
        file_path="module_a/models/sale.py",
        start_line=10,
        end_line=10,
        structural_locator="field:removed_field",
        impact=Impact.BLOCKER,
        confidence=Confidence.HIGH,
        scope=Scope.RUNTIME,
        title="Removed field",
        message="Field was removed",
    )
    f_blocker_confirmed = Finding.create(
        id="f-blk-conf",
        rule_id="RULE-BLK-01",
        file_path="module_a/models/res_partner.py",
        start_line=50,
        end_line=50,
        structural_locator="model:removed_model",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Removed model",
        message="Model was removed",
    )
    f_safe_fix = Finding.create(
        id="f-fix",
        rule_id="XML18-VIEW-TREE-LIST-001",
        file_path="module_a/views/partner.xml",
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
    f_test = Finding.create(
        id="f-test",
        rule_id="RULE-TEST",
        file_path="module_a/tests/test_flow.py",
        start_line=1,
        end_line=1,
        structural_locator="test_assert",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.TEST,
        title="Test issue",
        message="Test issue message",
    )
    return [f_deprecation, f_blocker_high, f_blocker_confirmed, f_safe_fix, f_test]


def test_deterministic_sorting_and_summary():
    report = MigrationReport(from_version=16, to_version=19)
    report.findings = create_sample_findings()
    report.sort_findings()
    summary = report.compute_summary()

    # Blocker confirmed must come before blocker high
    assert report.findings[0].id == "f-blk-conf"
    assert report.findings[1].id == "f-blk-high"

    # Summary checks
    assert summary["total"] == 5
    assert summary["confirmed_blockers"] == 1
    assert summary["high_confidence_review"] == 1
    assert summary["deprecations"] == 1
    assert summary["test_only"] == 1
    assert summary["safe_fixes_available"] == 1


def test_json_report_serialization_and_stability(tmp_path: Path):
    report1 = MigrationReport(from_version=16, to_version=19)
    report1.findings = create_sample_findings()

    report2 = MigrationReport(from_version=16, to_version=19)
    # Reverse input order to test deterministic ordering in output
    report2.findings = list(reversed(create_sample_findings()))

    json1 = serialize_report_to_json(report1)
    json2 = serialize_report_to_json(report2)

    # Identical output regardless of input collection order
    assert json1 == json2

    # Verify JSON file write and read
    out_file = tmp_path / "report.json"
    write_json_report(report1, out_file)
    data = read_json_report(out_file)

    assert data["schema_version"] == 1
    assert data["tool_version"] == "0.1.0"
    assert data["migration"] == {"from": 16, "to": 19}
    assert len(data["findings"]) == 5
    assert data["findings"][0]["id"] == "f-blk-conf"


def test_console_report_rendering():
    report = MigrationReport(from_version=16, to_version=19)
    report.findings = create_sample_findings()

    out = render_console_report(report)
    assert "Odoo Migration Analysis (v16 -> v19)" in out
    assert "Confirmed migration blockers" in out
    assert "Auto-fix candidates" in out
    assert "Manual review or unsupported fix" in out
    assert "f-blk-conf" in out or "RULE-BLK-01" in out
