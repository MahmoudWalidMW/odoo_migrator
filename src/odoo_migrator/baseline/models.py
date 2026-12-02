"""Baseline domain models for tracking finding waivers."""

from dataclasses import dataclass, field
import json
from typing import Any


@dataclass(frozen=True)
class BaselineEntry:
    """Represents a single waived finding in a baseline."""
    fingerprint: str
    rule_id: str
    file_path: str
    impact: str
    confidence: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "rule_id": self.rule_id,
            "file_path": self.file_path,
            "impact": self.impact,
            "confidence": self.confidence,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BaselineEntry":
        return cls(
            fingerprint=str(data.get("fingerprint", "")),
            rule_id=str(data.get("rule_id", "")),
            file_path=str(data.get("file_path", "")),
            impact=str(data.get("impact", "")),
            confidence=str(data.get("confidence", "")),
            reason=str(data.get("reason", "")),
        )


@dataclass
class BaselineFile:
    """Represents a persisted baseline file."""
    schema_version: int = 1
    source_version: int = 16
    target_version: int = 19
    config_fingerprint: str = ""
    rule_set_fingerprint: str = ""
    entries: list[BaselineEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "migration": {
                "source_version": self.source_version,
                "target_version": self.target_version,
            },
            "config_fingerprint": self.config_fingerprint,
            "rule_set_fingerprint": self.rule_set_fingerprint,
            "entries": [e.to_dict() for e in sorted(self.entries, key=lambda x: x.fingerprint)],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BaselineFile":
        schema_v = data.get("schema_version", 1)
        if schema_v != 1:
            raise ValueError(f"Incompatible baseline schema version: {schema_v} (expected 1)")

        migration_data = data.get("migration", {})
        entries_data = data.get("entries", [])

        return cls(
            schema_version=schema_v,
            source_version=int(migration_data.get("source_version", 16)),
            target_version=int(migration_data.get("target_version", 19)),
            config_fingerprint=str(data.get("config_fingerprint", "")),
            rule_set_fingerprint=str(data.get("rule_set_fingerprint", "")),
            entries=[BaselineEntry.from_dict(e) for e in entries_data],
        )

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent) + "\n"
