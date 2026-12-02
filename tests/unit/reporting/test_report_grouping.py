"""Unit tests for 9-group single-assignment report partition and safety invariants."""

from odoo_migrator.domain.enums import (
    Confidence,
    FindingStatus,
    FixPolicy,
    FixRisk,
    Impact,
    Scope,
)
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport, classify_finding_group


def _make_finding(
    fid: str,
    impact: Impact = Impact.BLOCKER,
    confidence: Confidence = Confidence.CONFIRMED,
    scope: Scope = Scope.RUNTIME,
    fix_policy: FixPolicy = FixPolicy.NONE,
    fix_risk: FixRisk = FixRisk.FORBIDDEN,
    rule_id: str = "RULE-01",
    status: FindingStatus = FindingStatus.DETECTED,
) -> Finding:
    return Finding.create(
        id=fid,
        rule_id=rule_id,
        file_path="custom_mod/models/sample.py",
        start_line=10,
        end_line=10,
        structural_locator="field:name",
        impact=impact,
        confidence=confidence,
        scope=scope,
        title="Test Finding",
        message="Details",
        fix_policy=fix_policy,
        fix_risk=fix_risk,
        status=status,
    )


def test_safety_invariant_confirmed_blocker_dominates_safe_fixes():
    """A confirmed blocker must NEVER be hidden into safe_fixes_available merely because a fixer exists."""
    f = _make_finding(
        "f-blocker-safe",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        rule_id="XML18-VIEW-TREE-LIST-001",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )
    group = classify_finding_group(f)
    assert group == "confirmed_blockers"


def test_safe_fixes_available_for_non_blocker():
    """An allowlisted safe fix with mechanical risk and non-blocker impact classifies as safe_fixes_available."""
    f = _make_finding(
        "f-comp-safe",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        rule_id="XML18-VIEW-TREE-LIST-001",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )
    group = classify_finding_group(f)
    assert group == "safe_fixes_available"


def test_test_scope_dominates_high_confidence():
    """A finding in TEST scope classifies as test_only, never leaking into high-confidence review."""
    f = _make_finding(
        "f-test-high",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        scope=Scope.TEST,
    )
    assert classify_finding_group(f) == "test_only"


def test_demo_scope_dominates():
    f = _make_finding(
        "f-demo",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        scope=Scope.DEMO,
    )
    assert classify_finding_group(f) == "demo_only"


def test_vendor_description_scope_dominates_deprecation():
    f = _make_finding(
        "f-vendor-dep",
        impact=Impact.DEPRECATION,
        confidence=Confidence.CONFIRMED,
        scope=Scope.VENDOR,
    )
    assert classify_finding_group(f) == "vendor_description"


def test_behavior_security_review_group():
    f_beh = _make_finding(
        "f-beh",
        impact=Impact.BEHAVIOR,
        confidence=Confidence.HIGH,
        scope=Scope.RUNTIME,
    )
    f_sec = _make_finding(
        "f-sec",
        impact=Impact.SECURITY,
        confidence=Confidence.HIGH,
        scope=Scope.RUNTIME,
    )
    assert classify_finding_group(f_beh) == "behavior_security_review"
    assert classify_finding_group(f_sec) == "behavior_security_review"


def test_deprecations_group():
    f = _make_finding(
        "f-dep",
        impact=Impact.DEPRECATION,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
    )
    assert classify_finding_group(f) == "deprecations"


def test_high_confidence_review_group():
    f = _make_finding(
        "f-high",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        scope=Scope.RUNTIME,
    )
    assert classify_finding_group(f) == "high_confidence_review"


def test_low_confidence_group():
    f = _make_finding(
        "f-low",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.LOW,
        scope=Scope.RUNTIME,
    )
    assert classify_finding_group(f) == "low_confidence"


def test_summary_counts_and_reconciliation():
    """Verify sum(9 groups) == total_active and total_detected == total_active + total_waived."""
    findings = [
        _make_finding("f1", impact=Impact.BLOCKER, confidence=Confidence.CONFIRMED),
        _make_finding("f2", impact=Impact.COMPATIBILITY, confidence=Confidence.HIGH),
        _make_finding("f3", impact=Impact.DEPRECATION, confidence=Confidence.CONFIRMED),
        _make_finding("f4", scope=Scope.TEST),
        _make_finding("f5", scope=Scope.DEMO),
        _make_finding("f6", scope=Scope.VENDOR),
        _make_finding("f7", impact=Impact.BEHAVIOR, confidence=Confidence.HIGH),
        _make_finding("f8", impact=Impact.COMPATIBILITY, confidence=Confidence.LOW),
        _make_finding(
            "f9",
            impact=Impact.COMPATIBILITY,
            confidence=Confidence.CONFIRMED,
            rule_id="XML18-VIEW-TREE-LIST-001",
            fix_policy=FixPolicy.SAFE_AUTO,
            fix_risk=FixRisk.MECHANICAL,
        ),
        # Waived finding
        _make_finding("f10_waived", status=FindingStatus.WAIVED),
    ]

    report = MigrationReport(findings=findings)
    summary = report.compute_summary()

    group_keys = [
        "test_only",
        "demo_only",
        "vendor_description",
        "confirmed_blockers",
        "safe_fixes_available",
        "behavior_security_review",
        "deprecations",
        "high_confidence_review",
        "low_confidence",
    ]

    sum_groups = sum(summary[k] for k in group_keys)
    assert sum_groups == summary["total_active"]
    assert summary["total_active"] == 9
    assert summary["total_waived"] == 1
    assert summary["total_detected"] == 10
    assert summary["total"] == 10


def test_meta_only_allowlisted_safe_auto_enters_safe_fixes_available():
    """Meta-test proving only an allowlisted safe fixer with SAFE_AUTO and MECHANICAL risk enters safe_fixes_available."""
    from odoo_migrator.fixers.registry import SAFE_FIX_ALLOWLIST

    # 1. AUTOMATIC policy alone does NOT qualify
    f_auto = _make_finding(
        "f_auto",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        rule_id="XML18-VIEW-TREE-LIST-001",
        fix_policy=FixPolicy.AUTOMATIC,
        fix_risk=FixRisk.MECHANICAL,
    )
    assert classify_finding_group(f_auto) != "safe_fixes_available"

    # 2. Non-allowlisted rule with SAFE_AUTO does NOT qualify
    f_non_allow = _make_finding(
        "f_non_allow",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        rule_id="SOME-OTHER-RULE-001",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )
    assert classify_finding_group(f_non_allow) != "safe_fixes_available"

    # 3. Non-mechanical risk with SAFE_AUTO does NOT qualify
    f_semantic = _make_finding(
        "f_semantic",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        rule_id="XML18-VIEW-TREE-LIST-001",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.SEMANTIC,
    )
    assert classify_finding_group(f_semantic) != "safe_fixes_available"

    # 4. Confirmed blocker with SAFE_AUTO dominates into confirmed_blockers
    f_blocker = _make_finding(
        "f_blocker",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        rule_id="XML18-VIEW-TREE-LIST-001",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )
    assert classify_finding_group(f_blocker) == "confirmed_blockers"

    # 5. Exactly allowlisted rule with SAFE_AUTO and MECHANICAL risk qualifies
    for allowed_rule in SAFE_FIX_ALLOWLIST:
        f_valid = _make_finding(
            "f_valid",
            impact=Impact.COMPATIBILITY,
            confidence=Confidence.CONFIRMED,
            rule_id=allowed_rule,
            fix_policy=FixPolicy.SAFE_AUTO,
            fix_risk=FixRisk.MECHANICAL,
        )
        assert classify_finding_group(f_valid) == "safe_fixes_available"

