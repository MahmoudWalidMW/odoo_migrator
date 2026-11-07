"""MigrationReport domain model with 9-group partition and backward-compatible schema."""

from dataclasses import dataclass, field
import json
from typing import Any

from odoo_migrator.domain.enums import (
    Confidence,
    FindingStatus,
    FixPolicy,
    FixRisk,
    Impact,
    Scope,
)
from odoo_migrator.domain.finding import Finding


def classify_finding_group(f: Finding) -> str:
    """
    Classify an active finding into one legacy risk/scope group.

    Automatic-fix availability is reported as an independent facet by
    :func:`has_safe_automatic_fix`; it must not be inferred from this group.
    """
    # 1. TEST-ONLY
    if f.scope == Scope.TEST:
        return "test_only"

    # 2. DEMO-ONLY
    if f.scope == Scope.DEMO:
        return "demo_only"

    # 3. VENDOR/DESCRIPTION
    if f.scope in (Scope.VENDOR, Scope.DESCRIPTION, Scope.GENERATED):
        return "vendor_description"

    # 4. CONFIRMED BLOCKERS (Dominates safe fixes)
    if f.impact == Impact.BLOCKER and f.confidence == Confidence.CONFIRMED:
        return "confirmed_blockers"

    # 5. SAFE FIXES AVAILABLE (Allowlisted SAFE_AUTO with mechanical risk)
    if (
        f.fix_policy is FixPolicy.SAFE_AUTO
        and f.fix_risk is FixRisk.MECHANICAL
    ):
        from odoo_migrator.fixers.registry import SAFE_FIX_ALLOWLIST
        if f.rule_id in SAFE_FIX_ALLOWLIST:
            return "safe_fixes_available"

    # 6. BEHAVIOR/SECURITY REVIEW
    if f.impact in (Impact.BEHAVIOR, Impact.SECURITY):
        return "behavior_security_review"

    # 7. DEPRECATIONS
    if f.impact == Impact.DEPRECATION:
        return "deprecations"

    # 8. HIGH-CONFIDENCE REVIEW
    if f.confidence in (Confidence.HIGH, Confidence.CONFIRMED):
        return "high_confidence_review"

    # 9. LOW-CONFIDENCE
    return "low_confidence"


def has_safe_automatic_fix(f: Finding) -> bool:
    """Return whether a finding has an allowlisted mechanical automatic fixer.

    This is intentionally a separate facet from the risk group.  A finding can
    be a confirmed blocker *and* have a safe mechanical codemod; neither fact
    should hide the other in the report.
    """
    if f.fix_policy is not FixPolicy.SAFE_AUTO or f.fix_risk is not FixRisk.MECHANICAL:
        return False
    from odoo_migrator.fixers.registry import SAFE_FIX_ALLOWLIST
    return f.rule_id in SAFE_FIX_ALLOWLIST


@dataclass
class MigrationReport:
    """Represents the complete deterministic migration report (Schema Version 1)."""
    schema_version: int = 1
    tool_version: str = "0.1.0"
    from_version: int = 16
    to_version: int = 19
    findings: list[Finding] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)

    # Phase 6 Additive Fields (Backward compatible)
    config_fingerprint: str = ""
    target_index_fingerprint: str | None = None
    target_index_coverage: str = "unknown"
    rule_set_fingerprint: str = ""
    fix_results: list[dict[str, Any]] = field(default_factory=list)
    validation_results: list[dict[str, Any]] = field(default_factory=list)
    ignored_scopes: list[str] = field(default_factory=list)
    baseline_info: dict[str, Any] | None = None

    def sort_findings(self) -> None:
        """
        Sort findings deterministically by:
        1. Impact rank (blocker first)
        2. Confidence rank (confirmed first)
        3. Module name (derived from file_path)
        4. Relative file path
        5. Start line
        6. Rule ID
        7. Fingerprint (tie breaker)
        """
        def sort_key(f: Finding):
            module_name = f.file_path.split("/")[0] if "/" in f.file_path else ""
            return (
                f.impact.rank,
                f.confidence.rank,
                module_name,
                f.file_path,
                f.start_line,
                f.rule_id,
                f.fingerprint,
            )

        self.findings.sort(key=sort_key)

    def compute_summary(self) -> dict[str, int]:
        """
        Compute aggregated single-assignment counts across the 9 report groups for active findings.
        Enforces: total_detected == total_active + total_waived
        and sum(active_group_counts) == total_active.
        """
        counts: dict[str, int] = {
            "total": len(self.findings),
            "total_detected": len(self.findings),
            "total_active": 0,
            "total_waived": 0,
            "confirmed_blockers": 0,
            "high_confidence_review": 0,
            "behavior_security_review": 0,
            "deprecations": 0,
            "test_only": 0,
            "demo_only": 0,
            "vendor_description": 0,
            "vendor_ignored": 0,  # Legacy alias for backward compatibility
            "low_confidence": 0,
            "safe_fixes_available": 0,
        }

        active_count = 0
        waived_count = 0

        for f in self.findings:
            if f.status == FindingStatus.WAIVED:
                waived_count += 1
                continue

            active_count += 1
            group = classify_finding_group(f)
            counts[group] = counts.get(group, 0) + 1

        counts["total_active"] = active_count
        counts["total_waived"] = waived_count
        counts["vendor_ignored"] = counts["vendor_description"]

        self.summary = counts
        return counts

    def to_dict(self) -> dict[str, Any]:
        self.sort_findings()
        self.compute_summary()
        result: dict[str, Any] = {
            "schema_version": self.schema_version,
            "tool_version": self.tool_version,
            "migration": {
                "from": self.from_version,
                "to": self.to_version,
            },
            "config_fingerprint": self.config_fingerprint,
            "target_index_fingerprint": self.target_index_fingerprint,
            "target_index_coverage": self.target_index_coverage,
            "rule_set_fingerprint": self.rule_set_fingerprint,
            "summary": self.summary,
            "diagnostics": self.diagnostics,
            "findings": [f.to_dict() for f in self.findings],
            "fix_results": self.fix_results,
            "validation_results": self.validation_results,
            "ignored_scopes": self.ignored_scopes,
        }
        if self.baseline_info is not None:
            result["baseline_info"] = self.baseline_info
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MigrationReport":
        """Load report from dictionary supporting legacy Phase 1 schema-v1 files."""
        schema_v = data.get("schema_version", 1)
        if schema_v != 1:
            raise ValueError(f"Unsupported report schema version: {schema_v} (expected 1)")

        migration_data = data.get("migration", {})
        findings_data = data.get("findings", [])

        report = cls(
            schema_version=1,
            tool_version=str(data.get("tool_version", "0.1.0")),
            from_version=int(migration_data.get("from", data.get("from_version", 16))),
            to_version=int(migration_data.get("to", data.get("to_version", 19))),
            findings=[Finding.from_dict(f) for f in findings_data],
            diagnostics=list(data.get("diagnostics", [])),
            config_fingerprint=str(data.get("config_fingerprint", "")),
            target_index_fingerprint=data.get("target_index_fingerprint"),
            target_index_coverage=str(data.get("target_index_coverage", "unknown")),
            rule_set_fingerprint=str(data.get("rule_set_fingerprint", "")),
            fix_results=list(data.get("fix_results", [])),
            validation_results=list(data.get("validation_results", [])),
            ignored_scopes=list(data.get("ignored_scopes", [])),
            baseline_info=data.get("baseline_info"),
        )
        report.sort_findings()
        report.compute_summary()
        return report

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)
