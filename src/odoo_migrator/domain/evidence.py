"""Evidence data model."""

from dataclasses import dataclass, field
from typing import Any
from odoo_migrator.domain.enums import EvidenceType


@dataclass(frozen=True)
class Evidence:
    """Represents a piece of evidence supporting a finding."""
    evidence_type: EvidenceType
    detail: str
    source_location: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "type": str(self.evidence_type.value),
            "detail": self.detail,
        }
        if self.source_location:
            result["source_location"] = self.source_location
        if self.metadata:
            result["metadata"] = self.metadata
        return result
