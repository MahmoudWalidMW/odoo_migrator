"""Validation package for project-level and fix-level structural integrity."""

from .idempotence import check_idempotence
from .models import (
    ProjectValidationReport,
    ValidationCategory,
    ValidationIssue,
    ValidationSeverity,
)
from .syntax import (
    validate_javascript_source,
    validate_manifest_path,
    validate_module_syntax,
    validate_project_syntax,
    validate_python_source,
    validate_xml_source,
)

__all__ = [
    "ProjectValidationReport",
    "ValidationCategory",
    "ValidationIssue",
    "ValidationSeverity",
    "check_idempotence",
    "validate_javascript_source",
    "validate_manifest_path",
    "validate_module_syntax",
    "validate_project_syntax",
    "validate_python_source",
    "validate_xml_source",
]

