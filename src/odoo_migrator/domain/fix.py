"""PatchPlan and FixResult domain models."""

from dataclasses import dataclass
from typing import Any


@dataclass
class PatchPlan:
    """Represents a planned modification to resolve a finding."""
    finding_id: str
    rule_id: str
    file_path: str
    original_content: str
    modified_content: str
    diff: str = ""
    is_safe: bool = False
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "rule_id": self.rule_id,
            "file_path": self.file_path,
            "diff": self.diff,
            "is_safe": self.is_safe,
            "description": self.description,
        }


@dataclass
class FixResult:
    """Represents the execution result of applying a PatchPlan."""
    finding_id: str
    rule_id: str
    file_path: str
    applied: bool
    error: str | None = None
    diff: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "rule_id": self.rule_id,
            "file_path": self.file_path,
            "applied": self.applied,
            "error": self.error,
            "diff": self.diff,
        }
