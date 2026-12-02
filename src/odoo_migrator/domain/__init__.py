"""Domain models and enums for odoo-migrator."""

from odoo_migrator.domain.enums import (
    Confidence,
    EvidenceType,
    FindingStatus,
    FixPolicy,
    FixRisk,
    Impact,
    Scope,
)
from odoo_migrator.domain.evidence import Evidence
from odoo_migrator.domain.finding import Finding, compute_fingerprint, normalize_relative_path
from odoo_migrator.domain.fix import FixResult, PatchPlan
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.domain.rule import RuleDefinition
from odoo_migrator.domain.validation import ValidationResult

__all__ = [
    "Confidence",
    "Evidence",
    "EvidenceType",
    "Finding",
    "FindingStatus",
    "FixPolicy",
    "FixResult",
    "FixRisk",
    "Impact",
    "MigrationReport",
    "PatchPlan",
    "RuleDefinition",
    "Scope",
    "ValidationResult",
    "compute_fingerprint",
    "normalize_relative_path",
]
