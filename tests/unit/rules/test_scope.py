"""Tests for explicit scope policy, impact calibration, and conservative unknown handling.

Regression tests prove:
1. runtime + blocker -> blocker allowed
2. unknown + runtime blocker rule -> NOT a confirmed runtime blocker
3. test/demo/vendor/description/generated -> never runtime blocker
4. UNKNOWN scope remains visible for review (not hidden)
"""

from odoo_migrator.domain.enums import Impact, Scope
from odoo_migrator.rules.scope import ScopePolicy


def test_runtime_blocker_allowed():
    """runtime + blocker -> blocker allowed."""
    policy = ScopePolicy()
    assert policy.calibrate_impact(Impact.BLOCKER, Scope.RUNTIME) is Impact.BLOCKER
    assert policy.is_runtime_blocker(Impact.BLOCKER, Scope.RUNTIME) is True


def test_unknown_scope_not_a_confirmed_runtime_blocker():
    """unknown + runtime blocker rule -> NOT a confirmed runtime blocker."""
    policy = ScopePolicy()

    # Impact is calibrated away from BLOCKER and RUNTIME
    calibrated = policy.calibrate_impact(Impact.BLOCKER, Scope.UNKNOWN)
    assert calibrated is not Impact.BLOCKER
    assert calibrated is not Impact.RUNTIME
    assert calibrated is Impact.COMPATIBILITY

    # is_runtime_blocker must strictly return False for UNKNOWN
    assert policy.is_runtime_blocker(Impact.BLOCKER, Scope.UNKNOWN) is False
    assert policy.is_runtime_blocker(calibrated, Scope.UNKNOWN) is False

    # But UNKNOWN observations are NOT hidden: they remain applicable to runtime rules
    assert policy.is_applicable((Scope.RUNTIME,), Scope.UNKNOWN) is True


def test_non_runtime_scopes_never_runtime_blockers():
    """test/demo/vendor/description/generated -> never runtime blocker."""
    policy = ScopePolicy()
    non_runtime_scopes = (
        Scope.TEST,
        Scope.DEMO,
        Scope.VENDOR,
        Scope.DESCRIPTION,
        Scope.GENERATED,
    )

    for scope in non_runtime_scopes:
        # Never a runtime blocker
        assert policy.is_runtime_blocker(Impact.BLOCKER, scope) is False
        assert policy.is_runtime_blocker(Impact.RUNTIME, scope) is False

        # Impact is always calibrated away from BLOCKER
        calibrated = policy.calibrate_impact(Impact.BLOCKER, scope)
        assert calibrated is not Impact.BLOCKER
        assert calibrated is not Impact.RUNTIME


def test_scope_applicability():
    policy = ScopePolicy()
    runtime_scopes = (Scope.RUNTIME,)

    # Matches runtime
    assert policy.is_applicable(runtime_scopes, Scope.RUNTIME) is True

    # Test/demo/vendor do not match runtime-only rule
    assert policy.is_applicable(runtime_scopes, Scope.TEST) is False
    assert policy.is_applicable(runtime_scopes, Scope.DEMO) is False
    assert policy.is_applicable(runtime_scopes, Scope.VENDOR) is False
    assert policy.is_applicable(runtime_scopes, Scope.DESCRIPTION) is False

    # Multi-scope rules
    multi_scopes = (Scope.RUNTIME, Scope.TEST)
    assert policy.is_applicable(multi_scopes, Scope.TEST) is True
    assert policy.is_applicable(multi_scopes, Scope.DEMO) is False
