"""Unit tests for backward-compatible loading of legacy Phase 1 schema-v1 reports."""

from pathlib import Path
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.reporting.console import render_console_report
from odoo_migrator.reporting.json_report import read_json_report


def test_load_legacy_schema_v1_fixture():
    fixture_path = Path("tests/fixtures/reports/phase1_legacy_v1_report.json")
    assert fixture_path.exists(), "Legacy report fixture must exist"

    raw_data = read_json_report(fixture_path)
    report = MigrationReport.from_dict(raw_data)

    # Required Phase 1 fields intact
    assert report.schema_version == 1
    assert report.tool_version == "0.1.0"
    assert report.from_version == 16
    assert report.to_version == 19
    assert len(report.findings) == 2

    # Deterministic Phase 6 additive defaults
    assert report.config_fingerprint == ""
    assert report.target_index_fingerprint is None
    assert report.target_index_coverage == "unknown"
    assert report.rule_set_fingerprint == ""
    assert report.fix_results == []
    assert report.validation_results == []
    assert report.ignored_scopes == []
    assert report.baseline_info is None

    # Summary populated with 9 groups
    assert report.summary["confirmed_blockers"] == 1
    assert report.summary["behavior_security_review"] == 1
    assert report.summary["total_active"] == 2

    # Renders to console without errors
    text = render_console_report(report)
    assert "Confirmed migration blockers" in text
    assert "Behavior or security review" in text
    assert "Total active findings" in text
