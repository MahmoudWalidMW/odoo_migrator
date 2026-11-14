"""Unit tests for TASK-C3: Log/Traceback Parser & Failure Classifier."""

from pathlib import Path

from odoo_migrator.campaign.classifier import (
    FailureClassificationCategory,
    classify_runtime_failure,
    scaffold_candidate_incident,
)
from odoo_migrator.campaign.log_parser import parse_odoo_install_log
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport


def test_parse_odoo_install_log_extracts_and_sanitizes_failures(tmp_path: Path) -> None:
    working_dir = tmp_path / "working_addons"
    mod_dir = working_dir / "custom_sale" / "views"
    mod_dir.mkdir(parents=True)
    xml_file = mod_dir / "sale_views.xml"
    xml_file.write_text("<odoo/>", encoding="utf-8")

    log_file = tmp_path / "odoorun_camp_12345678_it01_all.log"
    log_file.write_text(
        "2026-11-14 21:00:01,100 123 INFO odoorun_camp_12345678_it01_all odoo.modules.loading: Loading module custom_sale (1/1)\n"
        "2026-11-14 21:00:02,250 123 ERROR odoorun_camp_12345678_it01_all odoo.tools.convert: Parse error in custom_sale\n"
        "Traceback (most recent call last):\n"
        f'  File "{working_dir}/custom_sale/views/sale_views.xml", line 14, in arch\n'
        "odoo.tools.convert.ParseError: while parsing "
        f"{working_dir}/custom_sale/views/sale_views.xml:14, somewhere inside\n"
        "Element '<xpath expr=\"//field[@name='missing_field']\">' cannot be located in parent view\n",
        encoding="utf-8",
    )

    events = parse_odoo_install_log(
        log_file,
        custom_modules={"custom_sale"},
        working_addons_dir=working_dir,
    )
    assert len(events) == 1
    ev = events[0]
    assert ev.module == "custom_sale"
    assert ev.relative_file == "custom_sale/views/sale_views.xml"
    assert ev.line_number == 14
    assert ev.exception_type == "odoo.tools.convert.ParseError"
    assert "<CUSTOM_ADDONS>" in ev.sanitized_traceback
    assert "<DISPOSABLE_DB>" in ev.sanitized_traceback
    assert str(working_dir) not in ev.sanitized_traceback


def test_classifier_distinguishes_manual_finding_vs_static_gap_vs_business_blocker(tmp_path: Path) -> None:
    working_dir = tmp_path / "working_addons"
    (working_dir / "custom_sale" / "views").mkdir(parents=True)
    xml_file = working_dir / "custom_sale" / "views" / "sale_views.xml"
    xml_file.write_text("<odoo><record id='v1' model='ir.ui.view'/></odoo>\n", encoding="utf-8")

    log_file = tmp_path / "install.log"
    log_file.write_text(
        "2026-11-14 21:00:02,250 123 ERROR db odoo.tools.convert: Error\n"
        f"odoo.tools.convert.ParseError: while parsing {xml_file}:1\n"
        "Element '<field name=\"legacy_x\">' cannot be located in parent view\n",
        encoding="utf-8",
    )
    events = parse_odoo_install_log(log_file, {"custom_sale"}, working_addons_dir=working_dir)
    assert len(events) == 1

    # Case 1: No static finding exists -> classified as STATIC_DETECTION_GAP & scaffolds candidate incident
    empty_report = MigrationReport()
    classified_gap = classify_runtime_failure(events[0], empty_report)
    assert classified_gap.category is FailureClassificationCategory.STATIC_DETECTION_GAP

    inc_dir = scaffold_candidate_incident(classified_gap, tmp_path / "camp", working_dir)
    assert (inc_dir / "metadata.toml").is_file()
    assert (inc_dir / "error.txt").is_file()
    assert (inc_dir / "before" / "views" / "sale_views.xml").is_file()

    # Case 2: Matching MANUAL finding exists -> classified as COVERED_MANUAL_FINDING
    manual_finding = Finding.create(
        id="f-1",
        rule_id="XML19-VIEW-XPATH-BROKEN-001",
        file_path="custom_sale/views/sale_views.xml",
        start_line=1,
        end_line=1,
        structural_locator="xpath:1",
        impact=Impact.BLOCKER,
        confidence=Confidence.HIGH,
        scope=Scope.RUNTIME,
        title="Broken XPath",
        message="Cannot locate field",
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.SEMANTIC,
    )
    report_with_manual = MigrationReport(findings=[manual_finding])
    classified_manual = classify_runtime_failure(events[0], report_with_manual)
    assert classified_manual.category is FailureClassificationCategory.COVERED_MANUAL_FINDING
    assert classified_manual.matched_finding_fingerprints == [manual_finding.fingerprint]
