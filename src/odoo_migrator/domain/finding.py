"""Finding domain model with deterministic fingerprinting."""

from dataclasses import dataclass, field
import hashlib
from pathlib import PurePosixPath
from typing import Any

from odoo_migrator.domain.enums import (
    Confidence,
    FindingStatus,
    FixPolicy,
    FixRisk,
    Impact,
    Scope,
)
from odoo_migrator.domain.evidence import Evidence


def normalize_relative_path(path: str) -> str:
    """Normalize file path to POSIX relative format without leading slashes or dots."""
    p = PurePosixPath(path.replace("\\", "/"))
    parts = [part for part in p.parts if part not in ("", ".")]
    return "/".join(parts)


def compute_fingerprint(
    rule_id: str,
    relative_file_path: str,
    structural_locator: str,
) -> str:
    """
    Compute a stable semantic fingerprint for a finding.
    
    Includes:
    - rule_id
    - normalized relative file path
    - normalized structural locator / matched syntax
    
    Excludes:
    - timestamps
    - absolute machine paths
    - random UUIDs
    - line numbers (so line shifts do not break fingerprint when locator is stable)
    """
    norm_path = normalize_relative_path(relative_file_path)
    norm_locator = structural_locator.strip()
    key = f"{rule_id.strip()}:{norm_path}:{norm_locator}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


@dataclass
class Finding:
    """Represents a migration issue discovered by a scanner/rule."""
    id: str
    rule_id: str
    file_path: str  # Relative path to project root
    start_line: int
    end_line: int
    fingerprint: str

    impact: Impact
    confidence: Confidence
    scope: Scope

    title: str
    message: str
    suggestion: str = ""

    fix_policy: FixPolicy = FixPolicy.NONE
    fix_risk: FixRisk = FixRisk.FORBIDDEN
    status: FindingStatus = FindingStatus.DETECTED

    evidence: list[Evidence] = field(default_factory=list)
    target_context: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        id: str,
        rule_id: str,
        file_path: str,
        start_line: int,
        end_line: int,
        structural_locator: str,
        impact: Impact,
        confidence: Confidence,
        scope: Scope,
        title: str,
        message: str,
        suggestion: str = "",
        fix_policy: FixPolicy = FixPolicy.NONE,
        fix_risk: FixRisk = FixRisk.FORBIDDEN,
        status: FindingStatus = FindingStatus.DETECTED,
        evidence: list[Evidence] | None = None,
        target_context: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> "Finding":
        """Factory method that automatically computes a stable semantic fingerprint."""
        norm_path = normalize_relative_path(file_path)
        fp = compute_fingerprint(rule_id, norm_path, structural_locator)
        meta = dict(metadata or {})
        meta.setdefault("structural_locator", structural_locator)
        return cls(
            id=id,
            rule_id=rule_id,
            file_path=norm_path,
            start_line=start_line,
            end_line=end_line,
            fingerprint=fp,
            impact=impact,
            confidence=confidence,
            scope=scope,
            title=title,
            message=message,
            suggestion=suggestion,
            fix_policy=fix_policy,
            fix_risk=fix_risk,
            status=status,
            evidence=evidence or [],
            target_context=target_context or {},
            metadata=meta,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "rule_id": self.rule_id,
            "file_path": self.file_path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "fingerprint": self.fingerprint,
            "impact": str(self.impact.value),
            "confidence": str(self.confidence.value),
            "scope": str(self.scope.value),
            "title": self.title,
            "message": self.message,
            "suggestion": self.suggestion,
            "fix_policy": str(self.fix_policy.value),
            "fix_risk": str(self.fix_risk.value),
            "status": str(self.status.value),
            "evidence": [e.to_dict() for e in self.evidence],
            "target_context": self.target_context,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Finding":
        return cls(
            id=data.get("id", data.get("fingerprint", "")),
            rule_id=data.get("rule_id", ""),
            file_path=normalize_relative_path(data.get("file_path", "")),
            start_line=int(data.get("start_line", 1)),
            end_line=int(data.get("end_line", 1)),
            fingerprint=data.get("fingerprint", ""),
            impact=Impact(data["impact"]),
            confidence=Confidence(data["confidence"]),
            scope=Scope(data["scope"]),
            title=data.get("title", ""),
            message=data.get("message", ""),
            suggestion=data.get("suggestion", ""),
            fix_policy=FixPolicy(data.get("fix_policy", "none")),
            fix_risk=FixRisk(data.get("fix_risk", "forbidden")),
            status=FindingStatus(data.get("status", "detected")),
            evidence=[Evidence.from_dict(e) for e in data.get("evidence", [])],
            target_context=dict(data.get("target_context", {})),
            metadata=dict(data.get("metadata", {})),
        )
