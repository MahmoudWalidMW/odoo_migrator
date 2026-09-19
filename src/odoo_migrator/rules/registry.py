"""Immutable rule metadata, lifecycle validation, and deterministic registry."""

from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json
from typing import Sequence

from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.rules.evaluation import EvaluatorRegistry, get_default_evaluator_registry
from odoo_migrator.rules.packs import KNOWN_PACKS, compose_packs


class RuleLifecycle(StrEnum):
    PROJECT_SPECIFIC = "project_specific"
    CANDIDATE_GENERIC = "candidate_generic"
    PROMOTED = "promoted"
    REJECTED = "rejected"


class EvidenceRequirement(StrEnum):
    SOURCE_OBSERVATION = "source_observation"
    TARGET_MODEL_PRESENT = "target_model_present"
    TARGET_MODEL_ABSENT_CERTAIN = "target_model_absent_certain"
    TARGET_MODULE_PRESENT = "target_module_present"
    TARGET_MODULE_ABSENT_CERTAIN = "target_module_absent_certain"
    TARGET_FIELD_PRESENT = "target_field_present"
    TARGET_FIELD_ABSENT_CERTAIN = "target_field_absent_certain"
    TARGET_METHOD_PRESENT = "target_method_present"
    TARGET_METHOD_ABSENT_CERTAIN = "target_method_absent_certain"
    TARGET_XMLID_PRESENT = "target_xmlid_present"
    TARGET_XMLID_ABSENT_CERTAIN = "target_xmlid_absent_certain"
    DIRECT_PARENT_VIEW_AVAILABLE = "direct_parent_view_available"


@dataclass(frozen=True)
class RuleDefinition:
    rule_id: str
    title: str
    explanation: str
    suggestion: str
    observation_kinds: tuple[str, ...]
    packs: tuple[str, ...]
    from_min: int
    from_max: int
    to_min: int
    to_max: int
    scopes: tuple[Scope, ...]
    impact: Impact
    confidence: Confidence
    fix_policy: FixPolicy
    fix_risk: FixRisk
    evidence_requirements: tuple[EvidenceRequirement, ...]
    evaluator_id: str
    lifecycle: RuleLifecycle = RuleLifecycle.CANDIDATE_GENERIC
    positive_fixtures: tuple[str, ...] = ()
    negative_fixtures: tuple[str, ...] = ()

    def applies(self, source_version: int, target_version: int) -> bool:
        """Check if this rule is applicable for the given source and target versions."""
        return self.from_min <= source_version <= self.from_max and self.to_min <= target_version <= self.to_max

    def validate_promoted(self, evaluators: EvaluatorRegistry | None = None) -> None:
        """Validate metadata completeness, known pack membership, and evaluator binding."""
        if self.lifecycle is not RuleLifecycle.PROMOTED:
            raise ValueError("Only promoted rules can be validated as promoted")

        required_strings = (self.rule_id, self.title, self.explanation, self.suggestion, self.evaluator_id)
        if not all(required_strings) or not self.observation_kinds or not self.packs or not self.scopes:
            raise ValueError(f"Promoted rule {self.rule_id} has incomplete metadata")

        if self.from_min > self.from_max or self.to_min > self.to_max:
            raise ValueError(f"Promoted rule {self.rule_id} has invalid version range")

        if not self.evidence_requirements or not self.positive_fixtures or not self.negative_fixtures:
            raise ValueError(f"Promoted rule {self.rule_id} lacks evidence or fixtures")

        unknown_packs = set(self.packs) - KNOWN_PACKS
        if unknown_packs:
            raise ValueError(f"Promoted rule {self.rule_id} references unknown pack(s): {sorted(unknown_packs)}")

        if evaluators is not None and not evaluators.has(self.evaluator_id):
            raise ValueError(f"Promoted rule {self.rule_id} references unknown evaluator: {self.evaluator_id}")


class RuleRegistry:
    """Deterministic, version-aware registry for rules."""

    def __init__(
        self,
        rules: tuple[RuleDefinition, ...] | list[RuleDefinition] = (),
        evaluators: EvaluatorRegistry | None = None,
    ) -> None:
        self._rules: dict[str, RuleDefinition] = {}
        self._evaluators: EvaluatorRegistry | None = evaluators
        for rule in rules:
            self.register(rule)

    def register(
        self,
        rule: RuleDefinition,
        evaluators: EvaluatorRegistry | None = None,
    ) -> None:
        """Register a rule. Promoted rules are strictly validated against known packs and evaluators."""
        if rule.rule_id in self._rules:
            raise ValueError(f"Duplicate rule ID: {rule.rule_id}")

        if rule.lifecycle is RuleLifecycle.PROMOTED:
            active_evaluators = evaluators or self._evaluators or get_default_evaluator_registry()
            rule.validate_promoted(evaluators=active_evaluators)

        self._rules[rule.rule_id] = rule

    def active(
        self,
        source_version: int,
        target_version: int,
        packs: tuple[str, ...] | None = None,
    ) -> list[RuleDefinition]:
        """
        Return active promoted rules for the specified migration transition and packs.
        Candidate, project-specific, and rejected rules are NEVER returned as active production rules.
        """
        packs = packs or compose_packs(source_version, target_version)
        pack_set = set(packs)
        return [
            rule
            for rule in sorted(self._rules.values(), key=lambda item: item.rule_id)
            if rule.lifecycle is RuleLifecycle.PROMOTED
            and rule.applies(source_version, target_version)
            and bool(pack_set.intersection(rule.packs))
        ]

    def get(self, rule_id: str) -> RuleDefinition | None:
        return self._rules.get(rule_id)

    def all_rules(self) -> list[RuleDefinition]:
        return [self._rules[k] for k in sorted(self._rules.keys())]


def compute_rule_set_fingerprint(
    rules: RuleRegistry | Sequence[RuleDefinition],
) -> str:
    """
    Compute deterministic SHA-256 fingerprint for a set of production rules.
    Only includes stable RuleDefinition metadata fields that really exist:
    rule_id, lifecycle, version ranges, packs, observation_kinds, scopes,
    impact, confidence, fix_policy, fix_risk, evaluator_id, evidence_requirements.
    All collections are sorted deterministically; JSON serialized with sort_keys=True.
    """
    if isinstance(rules, RuleRegistry):
        rule_list = rules.all_rules()
    else:
        rule_list = list(rules)

    rule_items = []
    for r in sorted(rule_list, key=lambda x: x.rule_id):
        rule_items.append({
            "rule_id": r.rule_id,
            "lifecycle": r.lifecycle.value,
            "from_min": r.from_min,
            "from_max": r.from_max,
            "to_min": r.to_min,
            "to_max": r.to_max,
            "packs": sorted(r.packs),
            "observation_kinds": sorted(r.observation_kinds),
            "scopes": sorted([s.value for s in r.scopes]),
            "impact": r.impact.value,
            "confidence": r.confidence.value,
            "fix_policy": r.fix_policy.value,
            "fix_risk": r.fix_risk.value,
            "evaluator_id": r.evaluator_id,
            "evidence_requirements": sorted([e.value for e in r.evidence_requirements]),
        })

    serialized = json.dumps(rule_items, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
