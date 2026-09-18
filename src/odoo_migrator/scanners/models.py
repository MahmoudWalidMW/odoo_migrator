"""Deterministic scanner observations; deliberately separate from findings."""
from dataclasses import asdict, dataclass, field
from enum import StrEnum
import json
from typing import Any


class ResolutionCertainty(StrEnum):
    KNOWN = "known"
    UNKNOWN = "unknown"


@dataclass(frozen=True, order=True)
class SourceSpan:
    line: int
    column: int = 0
    end_line: int | None = None
    end_column: int | None = None


@dataclass(frozen=True)
class Observation:
    kind: str
    module: str
    file: str
    scope: str
    data: dict[str, Any] = field(default_factory=dict)
    span: SourceSpan | None = None
    context: dict[str, Any] = field(default_factory=dict)
    certainty: ResolutionCertainty = ResolutionCertainty.KNOWN
    scanner: str = "unknown"

    def sort_key(self) -> tuple:
        return (self.file, self.span.line if self.span else -1, self.span.column if self.span else -1, self.kind, json.dumps(self.data, sort_keys=True, default=str))

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["certainty"] = self.certainty.value
        return value


def normalized(observations: list[Observation]) -> list[Observation]:
    return sorted(observations, key=Observation.sort_key)
