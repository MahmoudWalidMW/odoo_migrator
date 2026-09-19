"""Tests for Incident knowledge records and explicit promotion lifecycle."""

import json
import pytest

from odoo_migrator.incidents.loader import load_incident_from_dict, load_incidents_from_file
from odoo_migrator.incidents.schema import IncidentLifecycle, IncidentRecord


def _make_incident():
    return IncidentRecord(
        incident_id="INC-2026-001",
        source_version=16,
        target_version=19,
        error_signature="AttributeError: 'sale.order' object has no attribute 'action_legacy'",
        root_cause="Legacy method action_legacy was removed in Odoo 19 core.",
        affected_target="sale.order",
        verified_fix_description="Replace action_legacy with action_confirm.",
        lifecycle=IncidentLifecycle.PROJECT_SPECIFIC,
    )


def test_project_specific_cannot_promote_directly():
    """PROJECT_SPECIFIC -> promote() => rejected."""
    incident = _make_incident()
    assert incident.lifecycle is IncidentLifecycle.PROJECT_SPECIFIC

    with pytest.raises(ValueError, match="Cannot promote incident currently in state 'project_specific'"):
        incident.promote("PY19-SALE-ACTION-001")


def test_project_specific_to_candidate_to_promoted():
    """PROJECT_SPECIFIC -> mark_candidate_generic() -> promote(valid_rule_id) => PROMOTED."""
    incident = _make_incident()

    # Step 1: Explicit review marks it as candidate generic
    candidate = incident.mark_candidate_generic()
    assert candidate.lifecycle is IncidentLifecycle.CANDIDATE_GENERIC
    assert candidate.promoted_rule_id is None

    # Step 2: Explicit human promotion with valid rule ID
    promoted = candidate.promote("PY19-SALE-ACTION-001")
    assert promoted.lifecycle is IncidentLifecycle.PROMOTED
    assert promoted.promoted_rule_id == "PY19-SALE-ACTION-001"


def test_candidate_to_rejected():
    """candidate -> reject(reason) => REJECTED."""
    incident = _make_incident().mark_candidate_generic()
    assert incident.lifecycle is IncidentLifecycle.CANDIDATE_GENERIC

    rejected = incident.reject("Specific custom workaround not applicable generally.")
    assert rejected.lifecycle is IncidentLifecycle.REJECTED
    assert rejected.rejection_reason == "Specific custom workaround not applicable generally."
    assert rejected.promoted_rule_id is None


def test_no_automatic_promotion():
    """No automatic transition or promotion without explicit inputs."""
    incident = _make_incident().mark_candidate_generic()

    # Promotion without explicit non-empty promoted_rule_id fails
    with pytest.raises(ValueError, match="requires an explicit non-empty promoted_rule_id"):
        incident.promote("")

    with pytest.raises(ValueError, match="requires an explicit non-empty promoted_rule_id"):
        incident.promote(None)  # type: ignore

    # Rejection without reason fails
    with pytest.raises(ValueError, match="requires an explicit non-empty reason"):
        incident.reject("")


def test_cannot_promote_from_rejected():
    candidate = _make_incident().mark_candidate_generic()
    rejected = candidate.reject("Too specific")
    with pytest.raises(ValueError, match="Cannot promote incident currently in state 'rejected'"):
        rejected.promote("SOME-RULE-001")


def test_incident_serialization_roundtrip(tmp_path):
    incident = _make_incident().mark_candidate_generic()
    data = incident.to_dict()

    restored = load_incident_from_dict(data)
    assert restored.incident_id == incident.incident_id
    assert restored.lifecycle == IncidentLifecycle.CANDIDATE_GENERIC
    assert restored.error_signature == incident.error_signature

    # Test file loader
    file_path = tmp_path / "incidents.json"
    file_path.write_text(json.dumps([data]), encoding="utf-8")

    loaded_list = load_incidents_from_file(file_path)
    assert len(loaded_list) == 1
    assert loaded_list[0].incident_id == incident.incident_id
