"""Tests for rule evaluators, evaluation states, and EvaluatorRegistry."""

import pytest

from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.rules.evaluation import (
    EvaluationState,
    EvaluatorRegistry,
    EvidenceState,
    get_default_evaluator_registry,
    source_observation_evaluator,
    target_backed_evaluator,
)
from odoo_migrator.rules.registry import EvidenceRequirement, RuleDefinition, RuleLifecycle
from odoo_migrator.scanners.models import Observation
from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import (
    SourceOrigin,
    TargetIndexData,
    TargetIndexMetadata,
    TargetLocation,
    TargetModelInfo,
    TargetModuleInfo,
)


def _make_rule(evidence_requirements):
    return RuleDefinition(
        rule_id="TEST-EVAL-001",
        title="Eval rule",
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
        evidence_requirements=evidence_requirements,
        evaluator_id="target_backed",
        lifecycle=RuleLifecycle.PROMOTED,
        positive_fixtures=("pos.py",),
        negative_fixtures=("neg.py",),
    )


def _make_index_with_sale(is_complete_target: bool = True):
    loc = TargetLocation(SourceOrigin.COMMUNITY, "sale", "models/sale.py", 1)
    metadata = TargetIndexMetadata(
        schema_version=1,
        target_version=19,
        is_complete_target=is_complete_target,
    )
    data = TargetIndexData(
        metadata=metadata,
        modules={"sale": TargetModuleInfo("sale", SourceOrigin.COMMUNITY, "sale/__manifest__.py")},
        all_module_providers={"sale": [TargetModuleInfo("sale", SourceOrigin.COMMUNITY, "sale/__manifest__.py")]},
        models={"sale.order": [TargetModelInfo("sale.order", "SaleOrder", [], {}, loc)]},
    )
    return TargetSourceIndex(data)


def test_source_observation_evaluator():
    rule = _make_rule((EvidenceRequirement.SOURCE_OBSERVATION,))
    obs_match = Observation("CALL_METHOD", "x", "a.py", "runtime")
    obs_mismatch = Observation("OTHER", "x", "a.py", "runtime")

    res1 = source_observation_evaluator(rule, obs_match, None, {})
    assert res1.state is EvaluationState.MATCH

    res2 = source_observation_evaluator(rule, obs_mismatch, None, {})
    assert res2.state is EvaluationState.NO_MATCH


def test_observation_match_alone_is_insufficient():
    """Observation match alone is insufficient when target evidence is required."""
    rule = _make_rule((EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_MODEL_ABSENT_CERTAIN))
    obs = Observation("CALL_METHOD", "x", "a.py", "runtime", data={"model": "sale.order"})
    index = _make_index_with_sale(is_complete_target=True)

    # Model is present in target index, so absence requirement fails
    result = target_backed_evaluator(rule, obs, index, {})
    assert result.state is EvaluationState.NO_MATCH
    assert "unsatisfied" in result.reason.lower()


def test_unknown_evidence_results_in_insufficient_evidence_never_match():
    """UNKNOWN target evidence results in INSUFFICIENT_EVIDENCE and NEVER MATCH."""
    rule = _make_rule((EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_MODEL_ABSENT_CERTAIN))
    obs = Observation("CALL_METHOD", "x", "a.py", "runtime", data={"model": "obsolete.model"})

    # Case 1: Target index is None -> UNKNOWN evidence
    result_none = target_backed_evaluator(rule, obs, None, {})
    assert result_none.state is EvaluationState.INSUFFICIENT_EVIDENCE
    assert result_none.state is not EvaluationState.MATCH

    # Case 2: Target index is partial (is_complete_target=False) -> UNKNOWN evidence
    partial_index = _make_index_with_sale(is_complete_target=False)
    result_partial = target_backed_evaluator(rule, obs, partial_index, {})
    assert result_partial.state is EvaluationState.INSUFFICIENT_EVIDENCE
    assert result_partial.state is not EvaluationState.MATCH


def test_target_backed_evaluator_match_when_all_satisfied():
    rule = _make_rule((EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_MODEL_ABSENT_CERTAIN))
    obs = Observation("CALL_METHOD", "x", "a.py", "runtime", data={"model": "obsolete.model"})
    index = _make_index_with_sale(is_complete_target=True)

    result = target_backed_evaluator(rule, obs, index, {})
    assert result.state is EvaluationState.MATCH
    assert result.target_context["model"] == "obsolete.model"
    assert result.target_context["absent"] is True


def test_evaluator_registry_operations():
    registry = EvaluatorRegistry()
    registry.register("custom", source_observation_evaluator)
    assert registry.has("custom") is True
    assert "custom" in registry
    assert registry.get("custom") is source_observation_evaluator

    with pytest.raises(ValueError, match="Duplicate evaluator ID"):
        registry.register("custom", source_observation_evaluator)

    with pytest.raises(ValueError, match="Unknown evaluator"):
        registry.get("unregistered_evaluator")

    with pytest.raises(ValueError, match="Invalid evaluator ID"):
        registry.register("", source_observation_evaluator)


def test_default_evaluator_registry():
    default_reg = get_default_evaluator_registry()
    assert default_reg.has("source_observation")
    assert default_reg.has("target_backed")
