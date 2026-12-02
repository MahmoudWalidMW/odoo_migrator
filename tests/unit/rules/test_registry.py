"""Tests for RuleRegistry, RuleDefinition, and promoted rule validation."""

import pytest

from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.rules.evaluation import EvaluatorRegistry, source_observation_evaluator
from odoo_migrator.rules.registry import (
    EvidenceRequirement,
    RuleDefinition,
    RuleLifecycle,
    RuleRegistry,
)


def _make_valid_promoted_rule(
    rule_id: str = "TEST-SYNTHETIC-001",
    evaluator_id: str = "source_observation",
    packs: tuple[str, ...] = ("target_19",),
    lifecycle: RuleLifecycle = RuleLifecycle.PROMOTED,
    evidence_requirements: tuple[EvidenceRequirement, ...] = (EvidenceRequirement.SOURCE_OBSERVATION,),
    positive_fixtures: tuple[str, ...] = ("fixtures/pos.py",),
    negative_fixtures: tuple[str, ...] = ("fixtures/neg.py",),
) -> RuleDefinition:
    return RuleDefinition(
        rule_id=rule_id,
        title="Synthetic rule title",
        explanation="Explanation of synthetic rule.",
        suggestion="Suggested fix for synthetic rule.",
        observation_kinds=("CALL_METHOD",),
        packs=packs,
        from_min=16,
        from_max=16,
        to_min=19,
        to_max=19,
        scopes=(Scope.RUNTIME,),
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.FORBIDDEN,
        evidence_requirements=evidence_requirements,
        evaluator_id=evaluator_id,
        lifecycle=lifecycle,
        positive_fixtures=positive_fixtures,
        negative_fixtures=negative_fixtures,
    )


def test_promoted_rule_registration_succeeds_with_valid_metadata():
    rule = _make_valid_promoted_rule()
    registry = RuleRegistry([rule])
    assert registry.get("TEST-SYNTHETIC-001") is rule
    active = registry.active(16, 19)
    assert len(active) == 1
    assert active[0].rule_id == "TEST-SYNTHETIC-001"


def test_unknown_evaluator_rejected_for_promoted_rule():
    rule = _make_valid_promoted_rule(evaluator_id="non_existent_evaluator_xyz")
    evaluators = EvaluatorRegistry()
    evaluators.register("source_observation", source_observation_evaluator)

    with pytest.raises(ValueError, match="unknown evaluator: non_existent_evaluator_xyz"):
        RuleRegistry([rule], evaluators=evaluators)


def test_unknown_pack_rejected_for_promoted_rule():
    rule = _make_valid_promoted_rule(packs=("unknown_pack_xyz",))
    with pytest.raises(ValueError, match="unknown pack"):
        RuleRegistry([rule])


def test_promoted_incomplete_rule_rejected():
    # Missing title
    rule_no_title = RuleDefinition(
        rule_id="TEST-INCOMPLETE-001",
        title="",
        explanation="Exp",
        suggestion="Sug",
        observation_kinds=("CALL_METHOD",),
        packs=("target_19",),
        from_min=16,
        from_max=16,
        to_min=19,
        to_max=19,
        scopes=(Scope.RUNTIME,),
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.FORBIDDEN,
        evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
        evaluator_id="source_observation",
        lifecycle=RuleLifecycle.PROMOTED,
        positive_fixtures=("pos.py",),
        negative_fixtures=("neg.py",),
    )
    with pytest.raises(ValueError, match="incomplete metadata"):
        RuleRegistry([rule_no_title])

    # No positive fixtures
    rule_no_fixtures = _make_valid_promoted_rule(positive_fixtures=())
    with pytest.raises(ValueError, match="lacks evidence or fixtures"):
        RuleRegistry([rule_no_fixtures])

    # Inverted version range
    rule_inverted = RuleDefinition(
        rule_id="TEST-INVERTED-001",
        title="Title",
        explanation="Exp",
        suggestion="Sug",
        observation_kinds=("CALL_METHOD",),
        packs=("target_19",),
        from_min=17,
        from_max=16,  # from_min > from_max
        to_min=19,
        to_max=19,
        scopes=(Scope.RUNTIME,),
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.FORBIDDEN,
        evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
        evaluator_id="source_observation",
        lifecycle=RuleLifecycle.PROMOTED,
        positive_fixtures=("pos.py",),
        negative_fixtures=("neg.py",),
    )
    with pytest.raises(ValueError, match="invalid version range"):
        RuleRegistry([rule_inverted])


def test_duplicate_rule_id_rejected():
    rule1 = _make_valid_promoted_rule("TEST-DUP-001")
    rule2 = _make_valid_promoted_rule("TEST-DUP-001")
    registry = RuleRegistry([rule1])
    with pytest.raises(ValueError, match="Duplicate rule ID: TEST-DUP-001"):
        registry.register(rule2)


def test_candidate_and_rejected_rules_generate_no_production_findings():
    candidate = _make_valid_promoted_rule(
        rule_id="TEST-CANDIDATE-001",
        lifecycle=RuleLifecycle.CANDIDATE_GENERIC,
    )
    rejected = _make_valid_promoted_rule(
        rule_id="TEST-REJECTED-001",
        lifecycle=RuleLifecycle.REJECTED,
    )
    project_specific = _make_valid_promoted_rule(
        rule_id="TEST-PROJECT-001",
        lifecycle=RuleLifecycle.PROJECT_SPECIFIC,
    )

    registry = RuleRegistry([candidate, rejected, project_specific])
    # All can be registered without strict promoted checks
    assert registry.get("TEST-CANDIDATE-001") is not None
    assert registry.get("TEST-REJECTED-001") is not None
    assert registry.get("TEST-PROJECT-001") is not None

    # But active() must NEVER return them
    active = registry.active(16, 19)
    assert len(active) == 0


def test_rule_version_applicability():
    rule = RuleDefinition(
        rule_id="TEST-VERSION-001",
        title="Title",
        explanation="Exp",
        suggestion="Sug",
        observation_kinds=("CALL",),
        packs=("16_to_17",),
        from_min=16,
        from_max=16,
        to_min=17,
        to_max=19,
        scopes=(Scope.RUNTIME,),
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.FORBIDDEN,
        evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
        evaluator_id="source_observation",
        lifecycle=RuleLifecycle.PROMOTED,
        positive_fixtures=("pos.py",),
        negative_fixtures=("neg.py",),
    )
    assert rule.applies(16, 19) is True
    assert rule.applies(16, 17) is True
    assert rule.applies(17, 19) is False
    assert rule.applies(16, 20) is False
