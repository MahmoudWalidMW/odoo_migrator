"""Incident fixture schema and validation helpers for Phase 7 regression corpus."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any
import tomllib

from odoo_migrator.rules.registry import RuleRegistry


class IncidentProvenance(StrEnum):
    REAL_VERIFIED = "REAL_VERIFIED"
    MINIMIZED_FROM_REAL_INCIDENT = "MINIMIZED_FROM_REAL_INCIDENT"
    SYNTHETIC_REGRESSION = "SYNTHETIC_REGRESSION"


class CorpusCapability(StrEnum):
    PRODUCTION_RULE_REGRESSION = "PRODUCTION_RULE_REGRESSION"
    STRUCTURAL_SCANNER_REGRESSION = "STRUCTURAL_SCANNER_REGRESSION"
    TARGET_INDEX_REGRESSION = "TARGET_INDEX_REGRESSION"
    CANDIDATE_INCIDENT_ONLY = "CANDIDATE_INCIDENT_ONLY"


@dataclass(frozen=True)
class IncidentMetadata:
    id: str
    provenance: IncidentProvenance
    capability: CorpusCapability
    source_version: int
    target_version: int
    kind: str
    root_cause: str
    verified_on_real_upgrade: bool
    expected_findings: tuple[str, ...] = ()
    expected_non_findings: tuple[str, ...] = ()
    expected_safe_fix: bool = False
    error_provenance: str = "historical"
    notes: str = ""

    @classmethod
    def from_toml_file(cls, path: Path) -> "IncidentMetadata":
        with open(path, "rb") as f:
            data = tomllib.load(f)
        return cls(
            id=str(data["id"]),
            provenance=IncidentProvenance(data["provenance"]),
            capability=CorpusCapability(data.get("capability", CorpusCapability.PRODUCTION_RULE_REGRESSION.value)),
            source_version=int(data["source_version"]),
            target_version=int(data["target_version"]),
            kind=str(data["kind"]),
            root_cause=str(data["root_cause"]),
            verified_on_real_upgrade=bool(data["verified_on_real_upgrade"]),
            expected_findings=tuple(data.get("expected_findings", [])),
            expected_non_findings=tuple(data.get("expected_non_findings", [])),
            expected_safe_fix=bool(data.get("expected_safe_fix", False)),
            error_provenance=str(data.get("error_provenance", "historical")),
            notes=str(data.get("notes", "")),
        )


def validate_incident_metadata(meta: IncidentMetadata, rule_registry: RuleRegistry) -> None:
    """Validate incident metadata against production registry capabilities and rules."""
    from odoo_migrator.fixers.registry import SAFE_FIX_ALLOWLIST

    valid_rule_ids = {r.rule_id for r in rule_registry.all_rules()}

    if meta.capability is CorpusCapability.PRODUCTION_RULE_REGRESSION:
        if not meta.expected_findings:
            raise ValueError(f"Incident {meta.id} marked PRODUCTION_RULE_REGRESSION but has no expected_findings")
        for rid in meta.expected_findings:
            if rid not in valid_rule_ids:
                raise ValueError(
                    f"Incident {meta.id} expects unknown rule ID '{rid}'. "
                    f"Must exist in production RuleRegistry: {sorted(valid_rule_ids)}"
                )
        for rid in meta.expected_non_findings:
            if rid not in valid_rule_ids:
                raise ValueError(
                    f"Incident {meta.id} expects non-finding for unknown rule ID '{rid}'."
                )
        if meta.expected_safe_fix:
            if not any(rid in SAFE_FIX_ALLOWLIST for rid in meta.expected_findings):
                raise ValueError(
                    f"Incident {meta.id} marked expected_safe_fix=True but none of {meta.expected_findings} "
                    f"is in SAFE_FIX_ALLOWLIST ({sorted(SAFE_FIX_ALLOWLIST)})"
                )
    else:
        # Scanner-only, target-index-only, or candidate-only MUST NOT expect production findings
        if meta.expected_findings:
            raise ValueError(
                f"Incident {meta.id} has capability '{meta.capability.value}' and therefore "
                f"MUST NOT declare production expected_findings: {meta.expected_findings}"
            )
        if meta.expected_safe_fix:
            raise ValueError(
                f"Incident {meta.id} has capability '{meta.capability.value}' and cannot have expected_safe_fix=True"
            )
