"""Unit tests for active production rule-set fingerprinting."""

from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.rules.registry import (
    EvidenceRequirement,
    RuleDefinition,
    RuleLifecycle,
    RuleRegistry,
    compute_rule_set_fingerprint,
)


def _make_rule(rule_id: str, impact: Impact = Impact.BLOCKER, fix_policy: FixPolicy = FixPolicy.NONE) -> RuleDefinition:
    return RuleDefinition(
        rule_id=rule_id,
        title=f"Title for {rule_id}",
        explanation="Explanation",
        suggestion="Suggestion",
        observation_kinds=("test_obs",),
        packs=("common",),
        from_min=16,
        from_max=16,
        to_min=19,
        to_max=19,
        scopes=(Scope.RUNTIME,),
        impact=impact,
        confidence=Confidence.CONFIRMED,
        fix_policy=fix_policy,
        fix_risk=FixRisk.FORBIDDEN,
        evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
        evaluator_id="source_observation",
        lifecycle=RuleLifecycle.PROMOTED,
        positive_fixtures=("pos.py",),
        negative_fixtures=("neg.py",),
    )


def test_rule_set_fingerprint_deterministic_order():
    r1 = _make_rule("RULE-A")
    r2 = _make_rule("RULE-B")
    r3 = _make_rule("RULE-C")

    # Order 1: A, B, C
    fp1 = compute_rule_set_fingerprint([r1, r2, r3])
    # Order 2: C, A, B
    fp2 = compute_rule_set_fingerprint([r3, r1, r2])
    # Order 3: B, C, A
    fp3 = compute_rule_set_fingerprint([r2, r3, r1])

    assert fp1 == fp2 == fp3


def test_rule_set_fingerprint_changes_on_material_metadata_change():
    r1 = _make_rule("RULE-A", impact=Impact.BLOCKER)
    fp1 = compute_rule_set_fingerprint([r1])

    # Alter impact
    r1_modified_impact = _make_rule("RULE-A", impact=Impact.DEPRECATION)
    fp2 = compute_rule_set_fingerprint([r1_modified_impact])
    assert fp1 != fp2

    # Alter fix policy
    r1_modified_policy = _make_rule("RULE-A", fix_policy=FixPolicy.SAFE_AUTO)
    fp3 = compute_rule_set_fingerprint([r1_modified_policy])
    assert fp1 != fp3


def test_rule_set_fingerprint_from_registry():
    r1 = _make_rule("RULE-A")
    r2 = _make_rule("RULE-B")

    reg = RuleRegistry()
    reg.register(r1)
    reg.register(r2)

    fp_reg = compute_rule_set_fingerprint(reg)
    fp_list = compute_rule_set_fingerprint([r2, r1])
    assert fp_reg == fp_list
