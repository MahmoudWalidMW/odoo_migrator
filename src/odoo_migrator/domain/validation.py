"""ValidationResult domain model."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ValidationResult:
    """Result of running a validator on original or modified content."""
    passed: bool
    validator_name: str
    file_path: str
    message: str = ""
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "validator_name": self.validator_name,
            "file_path": self.file_path,
            "message": self.message,
            "errors": self.errors,
        }
