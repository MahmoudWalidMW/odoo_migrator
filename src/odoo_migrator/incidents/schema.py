"""Typed domain schema for migration incident knowledge records.

Incident records are separate from RuleDefinition and represent real-world migration
issues, tracebacks, and verified resolutions. They follow an explicit promotion lifecycle:
PROJECT_SPECIFIC -> CANDIDATE_GENERIC -> PROMOTED or REJECTED.
No automatic promotion is permitted.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class IncidentLifecycle(StrEnum):
    """Lifecycle states for incident knowledge records."""
    PROJECT_SPECIFIC = "project_specific"
    CANDIDATE_GENERIC = "candidate_generic"
    PROMOTED = "promoted"
    REJECTED = "rejected"


@dataclass(frozen=True)
class IncidentRecord:
    """Represents a curated migration incident record."""
    incident_id: str
    source_version: int
    target_version: int
    error_signature: str
    root_cause: str
    affected_target: str
    verified_fix_description: str
    lifecycle: IncidentLifecycle = IncidentLifecycle.PROJECT_SPECIFIC
    promoted_rule_id: str | None = None
    rejection_reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def mark_candidate_generic(self) -> "IncidentRecord":
        """Transition from project_specific to candidate_generic."""
        if self.lifecycle is not IncidentLifecycle.PROJECT_SPECIFIC:
            raise ValueError(f"Cannot mark {self.lifecycle} incident as candidate_generic")
        return IncidentRecord(
            incident_id=self.incident_id,
            source_version=self.source_version,
            target_version=self.target_version,
            error_signature=self.error_signature,
            root_cause=self.root_cause,
            affected_target=self.affected_target,
            verified_fix_description=self.verified_fix_description,
            lifecycle=IncidentLifecycle.CANDIDATE_GENERIC,
            promoted_rule_id=None,
            rejection_reason=None,
            metadata=dict(self.metadata),
        )

    def promote(self, promoted_rule_id: str) -> "IncidentRecord":
        """
        Promote an incident to a verified generic rule.
        Requires explicit human action, lifecycle == CANDIDATE_GENERIC,
        and non-empty promoted_rule_id.
        Direct promotion from PROJECT_SPECIFIC is rejected.
        """
        if self.lifecycle is not IncidentLifecycle.CANDIDATE_GENERIC:
            raise ValueError(
                f"Cannot promote incident currently in state '{self.lifecycle}'. "
                "Incident must first be marked candidate_generic."
            )
        if not promoted_rule_id or not isinstance(promoted_rule_id, str) or not promoted_rule_id.strip():
            raise ValueError("Promotion requires an explicit non-empty promoted_rule_id")
        return IncidentRecord(
            incident_id=self.incident_id,
            source_version=self.source_version,
            target_version=self.target_version,
            error_signature=self.error_signature,
            root_cause=self.root_cause,
            affected_target=self.affected_target,
            verified_fix_description=self.verified_fix_description,
            lifecycle=IncidentLifecycle.PROMOTED,
            promoted_rule_id=promoted_rule_id.strip(),
            rejection_reason=None,
            metadata=dict(self.metadata),
        )

    def reject(self, reason: str) -> "IncidentRecord":
        """Reject an incident with an explicit reason."""
        if not reason or not isinstance(reason, str) or not reason.strip():
            raise ValueError("Rejection requires an explicit non-empty reason")
        return IncidentRecord(
            incident_id=self.incident_id,
            source_version=self.source_version,
            target_version=self.target_version,
            error_signature=self.error_signature,
            root_cause=self.root_cause,
            affected_target=self.affected_target,
            verified_fix_description=self.verified_fix_description,
            lifecycle=IncidentLifecycle.REJECTED,
            promoted_rule_id=None,
            rejection_reason=reason.strip(),
            metadata=dict(self.metadata),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "source_version": self.source_version,
            "target_version": self.target_version,
            "error_signature": self.error_signature,
            "root_cause": self.root_cause,
            "affected_target": self.affected_target,
            "verified_fix_description": self.verified_fix_description,
            "lifecycle": str(self.lifecycle.value),
            "promoted_rule_id": self.promoted_rule_id,
            "rejection_reason": self.rejection_reason,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IncidentRecord":
        return cls(
            incident_id=data["incident_id"],
            source_version=int(data["source_version"]),
            target_version=int(data["target_version"]),
            error_signature=data["error_signature"],
            root_cause=data["root_cause"],
            affected_target=data["affected_target"],
            verified_fix_description=data["verified_fix_description"],
            lifecycle=IncidentLifecycle(data.get("lifecycle", IncidentLifecycle.PROJECT_SPECIFIC.value)),
            promoted_rule_id=data.get("promoted_rule_id"),
            rejection_reason=data.get("rejection_reason"),
            metadata=dict(data.get("metadata", {})),
        )
