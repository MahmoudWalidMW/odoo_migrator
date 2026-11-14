"""Scope policy for rule applicability and impact calibration.

Ensures test/demo/vendor/description observations never silently become runtime blockers,
while treating unknown scope conservatively.
"""

from dataclasses import dataclass
from odoo_migrator.domain.enums import Confidence, Impact, Scope

RUNTIME_LIKE_SCOPES: frozenset[Scope] = frozenset({
    Scope.RUNTIME,
    Scope.UPGRADE,
    Scope.FRESH_INSTALL,
})

NON_RUNTIME_SCOPES: frozenset[Scope] = frozenset({
    Scope.TEST,
    Scope.DEMO,
    Scope.VENDOR,
    Scope.DESCRIPTION,
    Scope.GENERATED,
})


@dataclass(frozen=True)
class ScopePolicy:
    """Evaluates scope applicability and calibrates impact based on scope context."""

    def is_applicable(
        self,
        rule_scopes: tuple[Scope, ...] | list[Scope],
        observation_scope: Scope,
        allow_test_demo: bool = False,
    ) -> bool:
        """
        Check if an observation's scope matches a rule's declared scopes.
        Unknown scope is handled conservatively: if the rule applies to runtime,
        unknown scope is considered applicable.
        """
        if observation_scope in rule_scopes:
            return True
        if allow_test_demo and observation_scope in (Scope.TEST, Scope.DEMO) and Scope.RUNTIME in rule_scopes:
            return True
        if observation_scope is Scope.UNKNOWN and Scope.RUNTIME in rule_scopes:
            return True
        return False

    def calibrate_impact(self, rule_impact: Impact, observation_scope: Scope) -> Impact:
        """
        Calibrate finding impact by observation scope.
        Test, demo, vendor, and description observations must never produce runtime blockers.
        Unknown scope remains conservative (retains original rule impact).
        """
        if observation_scope in (Scope.TEST, Scope.DEMO):
            if rule_impact in (Impact.BLOCKER, Impact.RUNTIME):
                return Impact.COMPATIBILITY
            return rule_impact

        if observation_scope in (Scope.VENDOR, Scope.DESCRIPTION):
            if rule_impact in (Impact.BLOCKER, Impact.RUNTIME, Impact.BEHAVIOR):
                return Impact.COSMETIC
            return rule_impact

        if observation_scope is Scope.GENERATED:
            if rule_impact in (Impact.BLOCKER, Impact.RUNTIME):
                return Impact.COMPATIBILITY
            return rule_impact

        if observation_scope is Scope.UNKNOWN:
            # Conservative: do not hide observation, but NEVER let it silently become a runtime blocker
            if rule_impact in (Impact.BLOCKER, Impact.RUNTIME):
                return Impact.COMPATIBILITY
            return rule_impact

        # RUNTIME, UPGRADE, FRESH_INSTALL
        return rule_impact

    def calibrate_confidence(
        self,
        rule_confidence: Confidence,
        observation_scope: Scope,
    ) -> Confidence:
        """
        Calibrate finding confidence by observation scope.
        A finding with UNKNOWN scope cannot remain HIGH or CONFIRMED runtime significance;
        it is downgraded to LOW.
        """
        if observation_scope is Scope.UNKNOWN:
            if rule_confidence in (Confidence.CONFIRMED, Confidence.HIGH):
                return Confidence.LOW
            return Confidence.LOW
        return rule_confidence

    def is_runtime_blocker(self, impact: Impact, scope: Scope) -> bool:
        """
        Determine if a finding is a genuine confirmed runtime blocker.
        Only RUNTIME-scoped findings with BLOCKER impact qualify.
        UNKNOWN, TEST, DEMO, VENDOR, DESCRIPTION, and GENERATED are never runtime blockers.
        """
        if scope is not Scope.RUNTIME:
            return False
        return impact is Impact.BLOCKER
