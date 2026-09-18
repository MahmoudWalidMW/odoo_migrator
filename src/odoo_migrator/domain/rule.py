"""Rule definition domain model."""

from dataclasses import dataclass, field
from typing import Any

from odoo_migrator.domain.enums import (
    Confidence,
    FixPolicy,
    FixRisk,
    Impact,
)


@dataclass
class RuleDefinition:
    """Represents the definition and metadata of a migration rule."""
    id: str
    title: str
    description: str = ""

    from_min: int = 16
    from_max: int = 16
    to_min: int = 19
    to_max: int = 19

    file_types: list[str] = field(default_factory=list)

    impact: Impact = Impact.COMPATIBILITY
    confidence: Confidence = Confidence.CONFIRMED
    fix_risk: FixRisk = FixRisk.MECHANICAL
    fix_policy: FixPolicy = FixPolicy.PROPOSE

    detector: str = ""
    fixer: str = ""

    requires_target_source: bool = False

    positive_fixtures: list[str] = field(default_factory=list)
    negative_fixtures: list[str] = field(default_factory=list)

    metadata: dict[str, Any] = field(default_factory=dict)

    def is_applicable(self, from_version: int, to_version: int, file_type: str) -> bool:
        """Check if this rule is applicable for the given migration versions and file type."""
        if not (self.from_min <= from_version <= self.from_max):
            return False
        if not (self.to_min <= to_version <= self.to_max):
            return False
        if self.file_types and file_type not in self.file_types:
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "from_min": self.from_min,
            "from_max": self.from_max,
            "to_min": self.to_min,
            "to_max": self.to_max,
            "file_types": self.file_types,
            "impact": str(self.impact.value),
            "confidence": str(self.confidence.value),
            "fix_risk": str(self.fix_risk.value),
            "fix_policy": str(self.fix_policy.value),
            "detector": self.detector,
            "fixer": self.fixer,
            "requires_target_source": self.requires_target_source,
            "positive_fixtures": self.positive_fixtures,
            "negative_fixtures": self.negative_fixtures,
            "metadata": self.metadata,
        }
