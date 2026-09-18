"""MigrationReport domain model."""

from dataclasses import dataclass, field
import json
from typing import Any

from odoo_migrator.domain.finding import Finding


@dataclass
class MigrationReport:
    """Represents the complete deterministic migration report."""
    schema_version: int = 1
    tool_version: str = "0.1.0"
    from_version: int = 16
    to_version: int = 19
    findings: list[Finding] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)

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
        """Compute aggregated counts across impact, confidence, and scope categories."""
        counts: dict[str, int] = {
            "total": len(self.findings),
            "confirmed_blockers": 0,
            "high_confidence_review": 0,
            "deprecations": 0,
            "test_only": 0,
            "demo_only": 0,
            "vendor_ignored": 0,
            "safe_fixes_available": 0,
        }
        for f in self.findings:
            if f.scope.value == "test":
                counts["test_only"] += 1
                continue
            if f.scope.value == "demo":
                counts["demo_only"] += 1
                continue
            if f.scope.value in ("vendor", "description", "generated"):
                counts["vendor_ignored"] += 1
                continue

            # Files in runtime / upgrade / fresh_install scope
            if f.fix_policy.value == "automatic" and f.fix_risk.value == "mechanical":
                counts["safe_fixes_available"] += 1
            elif f.impact.value == "blocker" and f.confidence.value == "confirmed":
                counts["confirmed_blockers"] += 1
            elif f.impact.value == "deprecation":
                counts["deprecations"] += 1
            else:
                counts["high_confidence_review"] += 1

        self.summary = counts
        return counts

    def to_dict(self) -> dict[str, Any]:
        self.sort_findings()
        self.compute_summary()
        return {
            "schema_version": self.schema_version,
            "tool_version": self.tool_version,
            "migration": {
                "from": self.from_version,
                "to": self.to_version,
            },
            "summary": self.summary,
            "diagnostics": self.diagnostics,
            "findings": [f.to_dict() for f in self.findings],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)
