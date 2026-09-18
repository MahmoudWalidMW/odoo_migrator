"""Unit tests for domain models and deterministic fingerprinting."""

from odoo_migrator.domain import (
    Confidence,
    Evidence,
    EvidenceType,
    Finding,
    FindingStatus,
    FixPolicy,
    FixResult,
    FixRisk,
    Impact,
    MigrationReport,
    PatchPlan,
    RuleDefinition,
    Scope,
    ValidationResult,
    compute_fingerprint,
)


def test_fingerprint_deterministic_and_stable():
    rule_id = "PY19-FIELD-PARAM-BOOL-001"
    rel_path = "custom_module/models/res_partner.py"
    locator = "field:is_company:bool_param"

    fp1 = compute_fingerprint(rule_id, rel_path, locator)
    fp2 = compute_fingerprint(rule_id, rel_path, locator)

    # 1. Same finding produces same fingerprint twice
    assert fp1 == fp2
    assert len(fp1) == 64  # sha256 hex


def test_fingerprint_independent_of_repo_root_and_absolute_paths():
    rule_id = "PY19-FIELD-PARAM-BOOL-001"
    locator = "field:is_company:bool_param"

    # Suppose machine 1 has root /home/user1/repo and machine 2 has /var/jenkins/workspace
    rel_path_1 = "addons/my_module/models/res_partner.py"
    rel_path_2 = "./addons/my_module/models/res_partner.py"

    fp1 = compute_fingerprint(rule_id, rel_path_1, locator)
    fp2 = compute_fingerprint(rule_id, rel_path_2, locator)

    # Moving repository root does not change fingerprint
    assert fp1 == fp2


def test_fingerprint_unrelated_line_insertion_stability():
    rule_id = "XML18-TREE-LIST-001"
    rel_path = "my_module/views/partner_views.xml"
    locator = "xpath://tree[@string='Partners']"

    f1 = Finding.create(
        id="finding-1",
        rule_id=rule_id,
        file_path=rel_path,
        start_line=10,
        end_line=20,
        structural_locator=locator,
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Legacy tree view",
        message="Change tree to list",
    )

    # 10 lines inserted above: start_line is now 20, end_line is 30
    f2 = Finding.create(
        id="finding-2",
        rule_id=rule_id,
        file_path=rel_path,
        start_line=20,
        end_line=30,
        structural_locator=locator,
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Legacy tree view",
        message="Change tree to list",
    )

    assert f1.fingerprint == f2.fingerprint


def test_domain_model_creation_and_to_dict():
    ev = Evidence(
        evidence_type=EvidenceType.TARGET_SOURCE,
        detail="Model removed in Odoo 19",
        source_location="odoo/addons/base/models/ir_model.py:100",
    )
    assert ev.to_dict()["type"] == "target_source"

    f = Finding.create(
        id="F001",
        rule_id="RULE01",
        file_path="mod/file.py",
        start_line=1,
        end_line=1,
        structural_locator="def foo()",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Test finding",
        message="A test message",
        evidence=[ev],
    )
    d = f.to_dict()
    assert d["impact"] == "blocker"
    assert d["confidence"] == "confirmed"
    assert len(d["evidence"]) == 1

    rule = RuleDefinition(
        id="RULE01",
        title="Test Rule",
        from_min=16,
        from_max=16,
        to_min=19,
        to_max=19,
        file_types=["py"],
    )
    assert rule.is_applicable(16, 19, "py")
    assert not rule.is_applicable(17, 19, "py")
    assert not rule.is_applicable(16, 19, "xml")

    patch = PatchPlan(
        finding_id="F001",
        rule_id="RULE01",
        file_path="mod/file.py",
        original_content="foo",
        modified_content="bar",
    )
    assert patch.to_dict()["finding_id"] == "F001"

    fix_res = FixResult(
        finding_id="F001",
        rule_id="RULE01",
        file_path="mod/file.py",
        applied=True,
    )
    assert fix_res.to_dict()["applied"] is True

    val_res = ValidationResult(
        passed=True,
        validator_name="python_syntax",
        file_path="mod/file.py",
    )
    assert val_res.to_dict()["passed"] is True
