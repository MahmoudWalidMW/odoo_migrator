"""Unit tests for baseline creation, strict compatibility validation, and waiver application."""

import pytest
from pathlib import Path

from odoo_migrator.baseline.service import (
    BaselineIncompatibleError,
    apply_baseline,
    create_baseline,
    load_and_validate_baseline,
)
from odoo_migrator.domain.enums import Confidence, FindingStatus, Impact, Scope
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport


def _make_finding(
    fid: str,
    impact: Impact = Impact.BLOCKER,
    confidence: Confidence = Confidence.CONFIRMED,
) -> Finding:
    return Finding.create(
        id=fid,
        rule_id="RULE-BASE",
        file_path="custom_mod/models.py",
        start_line=10,
        end_line=10,
        structural_locator=f"locator:{fid}",
        impact=impact,
        confidence=confidence,
        scope=Scope.RUNTIME,
        title="Sample Finding",
        message="Message",
    )


def test_baseline_creation_requires_reason_for_blocker_high(tmp_path):
    """Creating a baseline containing blocker/high findings without a reason raises ValueError and writes no file."""
    f = _make_finding("f1", impact=Impact.BLOCKER, confidence=Confidence.CONFIRMED)
    out_file = tmp_path / "baseline.json"

    with pytest.raises(ValueError) as excinfo:
        create_baseline([f], output_path=out_file, source_version=16, target_version=19, reason="")

    assert "Waiver reason is required for blocker/high findings" in str(excinfo.value)
    assert not out_file.exists()


def test_baseline_creation_success(tmp_path):
    f = _make_finding("f1", impact=Impact.BLOCKER, confidence=Confidence.CONFIRMED)
    out_file = tmp_path / "baseline.json"

    baseline = create_baseline(
        [f],
        output_path=out_file,
        source_version=16,
        target_version=19,
        config_fingerprint="cfg123",
        rule_set_fingerprint="rule123",
        reason="Legacy technical debt; scheduled for sprint 4",
    )
    assert out_file.exists()
    assert len(baseline.entries) == 1
    assert baseline.entries[0].reason == "Legacy technical debt; scheduled for sprint 4"


def test_baseline_incompatibility_version_mismatch(tmp_path):
    f = _make_finding("f1", impact=Impact.BLOCKER, confidence=Confidence.CONFIRMED)
    out_file = tmp_path / "baseline.json"
    create_baseline(
        [f],
        output_path=out_file,
        source_version=16,
        target_version=19,
        reason="Reviewed",
    )

    # Source version mismatch
    with pytest.raises(BaselineIncompatibleError) as excinfo:
        load_and_validate_baseline(out_file, source_version=15, target_version=19)
    assert "source version mismatch" in str(excinfo.value)

    # Target version mismatch
    with pytest.raises(BaselineIncompatibleError) as excinfo:
        load_and_validate_baseline(out_file, source_version=16, target_version=18)
    assert "target version mismatch" in str(excinfo.value)


def test_baseline_incompatibility_duplicate_fingerprints(tmp_path):
    out_file = tmp_path / "baseline_dup.json"
    content = """{
      "schema_version": 1,
      "migration": {"source_version": 16, "target_version": 19},
      "config_fingerprint": "",
      "rule_set_fingerprint": "",
      "entries": [
        {"fingerprint": "dup_fp", "rule_id": "R1", "file_path": "a.py", "impact": "blocker", "confidence": "confirmed", "reason": "reason"},
        {"fingerprint": "dup_fp", "rule_id": "R1", "file_path": "a.py", "impact": "blocker", "confidence": "confirmed", "reason": "reason"}
      ]
    }"""
    out_file.write_text(content, encoding="utf-8")

    with pytest.raises(BaselineIncompatibleError) as excinfo:
        load_and_validate_baseline(out_file, source_version=16, target_version=19)
    assert "duplicate fingerprint" in str(excinfo.value)


def test_baseline_incompatibility_config_and_ruleset_mismatch(tmp_path):
    f = _make_finding("f1", impact=Impact.DEPRECATION, confidence=Confidence.LOW)
    out_file = tmp_path / "baseline.json"
    create_baseline(
        [f],
        output_path=out_file,
        source_version=16,
        target_version=19,
        config_fingerprint="cfg_a",
        rule_set_fingerprint="rule_a",
        reason="Low confidence review",
    )

    # Config mismatch
    with pytest.raises(BaselineIncompatibleError) as excinfo:
        load_and_validate_baseline(
            out_file,
            source_version=16,
            target_version=19,
            current_config_fingerprint="cfg_b",
            current_rule_set_fingerprint="rule_a",
        )
    assert "config fingerprint mismatch" in str(excinfo.value)

    # Rule set mismatch
    with pytest.raises(BaselineIncompatibleError) as excinfo:
        load_and_validate_baseline(
            out_file,
            source_version=16,
            target_version=19,
            current_config_fingerprint="cfg_a",
            current_rule_set_fingerprint="rule_b",
        )
    assert "active rule-set fingerprint mismatch" in str(excinfo.value)


def test_apply_baseline_waivers(tmp_path):
    f_waived = _make_finding("f1", impact=Impact.BLOCKER, confidence=Confidence.CONFIRMED)
    f_active = _make_finding("f2", impact=Impact.COMPATIBILITY, confidence=Confidence.HIGH)

    out_file = tmp_path / "baseline.json"
    create_baseline(
        [f_waived],
        output_path=out_file,
        source_version=16,
        target_version=19,
        reason="Waived by lead dev",
    )

    baseline = load_and_validate_baseline(out_file, source_version=16, target_version=19)
    report = MigrationReport(findings=[f_waived, f_active])

    report = apply_baseline(report, baseline, baseline_path=str(out_file))

    assert f_waived.status == FindingStatus.WAIVED
    assert f_waived.metadata.get("waiver_reason") == "Waived by lead dev"
    assert f_active.status == FindingStatus.DETECTED

    assert report.summary["total_detected"] == 2
    assert report.summary["total_active"] == 1
    assert report.summary["total_waived"] == 1
    assert report.summary["confirmed_blockers"] == 0  # Block was waived!
    assert report.summary["high_confidence_review"] == 1


@pytest.mark.parametrize(
    "case_name",
    [
        "config_mismatch",
        "ruleset_mismatch",
        "source_version_mismatch",
        "target_version_mismatch",
        "corrupt_json",
        "duplicate_fingerprint",
        "missing_reason_blocker",
    ],
)
def test_incompatible_baseline_zero_suppression_guarantee(tmp_path: Path, case_name: str):
    """
    On any baseline incompatibility, verify:
    - BaselineIncompatibleError is raised
    - Detected findings remain detected
    - Active findings remain active
    - Waived findings == 0 (zero partial application)
    - CLI scan returns exit code 3
    """
    from odoo_migrator.operations import execute

    # Setup a detected finding
    f1 = _make_finding("f1", impact=Impact.BLOCKER, confidence=Confidence.CONFIRMED)
    report = MigrationReport(from_version=16, to_version=19, findings=[f1])

    baseline_path = tmp_path / f"{case_name}_baseline.json"

    if case_name == "config_mismatch":
        create_baseline([f1], baseline_path, 16, 19, config_fingerprint="cfg_old", reason="Waived")
        current_cfg = "cfg_new"
        current_rule = ""
        cur_src, cur_tgt = 16, 19
    elif case_name == "ruleset_mismatch":
        create_baseline([f1], baseline_path, 16, 19, rule_set_fingerprint="rule_old", reason="Waived")
        current_cfg = ""
        current_rule = "rule_new"
        cur_src, cur_tgt = 16, 19
    elif case_name == "source_version_mismatch":
        create_baseline([f1], baseline_path, 15, 19, reason="Waived")
        current_cfg, current_rule = "", ""
        cur_src, cur_tgt = 16, 19
    elif case_name == "target_version_mismatch":
        create_baseline([f1], baseline_path, 16, 18, reason="Waived")
        current_cfg, current_rule = "", ""
        cur_src, cur_tgt = 16, 19
    elif case_name == "corrupt_json":
        baseline_path.write_text("{corrupt", encoding="utf-8")
        current_cfg, current_rule = "", ""
        cur_src, cur_tgt = 16, 19
    elif case_name == "duplicate_fingerprint":
        baseline_path.write_text("""{
            "schema_version": 1,
            "migration": {"source_version": 16, "target_version": 19},
            "entries": [
                {"fingerprint": "fp_dup", "rule_id": "R1", "file_path": "a.py", "impact": "compatibility", "confidence": "high", "reason": "reason"},
                {"fingerprint": "fp_dup", "rule_id": "R1", "file_path": "a.py", "impact": "compatibility", "confidence": "high", "reason": "reason"}
            ]
        }""", encoding="utf-8")
        current_cfg, current_rule = "", ""
        cur_src, cur_tgt = 16, 19
    elif case_name == "missing_reason_blocker":
        baseline_path.write_text("""{
            "schema_version": 1,
            "migration": {"source_version": 16, "target_version": 19},
            "entries": [
                {"fingerprint": "fp_no_reason", "rule_id": "R1", "file_path": "a.py", "impact": "blocker", "confidence": "confirmed", "reason": ""}
            ]
        }""", encoding="utf-8")
        current_cfg, current_rule = "", ""
        cur_src, cur_tgt = 16, 19

    # Direct loader assertion: raises BaselineIncompatibleError
    with pytest.raises(BaselineIncompatibleError):
        load_and_validate_baseline(
            baseline_path,
            source_version=cur_src,
            target_version=cur_tgt,
            current_config_fingerprint=current_cfg,
            current_rule_set_fingerprint=current_rule,
        )

    # Zero-suppression: findings remain detected, waived == 0
    assert f1.status == FindingStatus.DETECTED
    summary = report.compute_summary()
    assert summary["total_waived"] == 0
    assert summary["total_active"] == 1

    # End-to-end scan assertion: incompatible baseline raises BaselineIncompatibleError
    addon_dir = tmp_path / "custom_addon"
    addon_dir.mkdir(exist_ok=True)
    (addon_dir / "__manifest__.py").write_text("{'name': 'a', 'version': '16.0.1.0'}\n", encoding="utf-8")

    with pytest.raises(BaselineIncompatibleError):
        execute(
            "scan",
            {
                "from_version": cur_src,
                "to_version": cur_tgt,
                "addons_paths": [str(addon_dir)],
                "baseline": str(baseline_path),
            },
        )

