"""Validation domain models for structural project and patch validation."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ValidationSeverity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


class ValidationCategory(StrEnum):
    PYTHON = "python"
    XML = "xml"
    JAVASCRIPT = "javascript"
    MANIFEST = "manifest"
    IDEMPOTENCE = "idempotence"
    TARGET_INDEX = "target_index"
    GIT = "git"


@dataclass(frozen=True)
class ValidationIssue:
    """Structured validation diagnostic issue."""
    file_path: str
    line: int | None
    column: int | None
    category: ValidationCategory
    severity: ValidationSeverity
    code: str
    message: str
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_path": self.file_path,
            "line": self.line,
            "column": self.column,
            "category": self.category.value,
            "severity": self.severity.value,
            "code": self.code,
            "message": self.message,
            "context": self.context,
        }

    def sort_key(self) -> tuple[str, int, int, str, str]:
        return (
            self.file_path,
            self.line if self.line is not None else -1,
            self.column if self.column is not None else -1,
            self.code,
            self.message,
        )


@dataclass
class ProjectValidationReport:
    """Aggregate result of running project-level validators."""
    passed: bool = True
    issues: list[ValidationIssue] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)

    def add_issue(self, issue: ValidationIssue) -> None:
        self.issues.append(issue)
        if issue.severity == ValidationSeverity.ERROR:
            self.passed = False

    def sort_issues(self) -> None:
        self.issues.sort(key=ValidationIssue.sort_key)

    def compute_summary(self) -> dict[str, int]:
        errors = sum(1 for i in self.issues if i.severity == ValidationSeverity.ERROR)
        warnings = sum(1 for i in self.issues if i.severity == ValidationSeverity.WARNING)
        self.summary.update({
            "total_issues": len(self.issues),
            "errors": errors,
            "warnings": warnings,
        })
        self.passed = (errors == 0)
        return self.summary

    def to_dict(self) -> dict[str, Any]:
        self.sort_issues()
        self.compute_summary()
        return {
            "passed": self.passed,
            "summary": self.summary,
            "issues": [i.to_dict() for i in self.issues],
            "diagnostics": self.diagnostics,
        }
