"""Typed data models for safe migration fixers and patch plans."""

from dataclasses import dataclass, field
from enum import StrEnum
import hashlib
from typing import Any


class FixStatus(StrEnum):
    """Deterministic status for fixer execution results."""
    APPLIED = "applied"
    SKIPPED_NOT_ALLOWLISTED = "skipped_not_allowlisted"
    SKIPPED_UNSAFE = "skipped_unsafe"
    SKIPPED_STALE = "skipped_stale"
    SKIPPED_AMBIGUOUS = "skipped_ambiguous"
    SKIPPED_ALREADY_FIXED = "skipped_already_fixed"
    FAILED_VALIDATION = "failed_validation"
    FAILED_WRITE = "failed_write"


@dataclass(frozen=True)
class SourceEdit:
    """A precise, non-overlapping replacement slice within decoded source text.

    Note: ``start_byte`` and ``end_byte`` store 0-based Python ``str`` character
    offsets into the decoded UTF-8 text (field names retained for backward
    compatibility). Use ``ast_pos_to_char_offset`` when converting Python AST
    UTF-8 byte ``col_offset`` values.
    """
    start_byte: int
    end_byte: int
    replacement: str
    description: str = ""

    def __post_init__(self) -> None:
        if self.start_byte < 0:
            raise ValueError(f"start_byte must be non-negative, got {self.start_byte}")
        if self.end_byte < self.start_byte:
            raise ValueError(f"end_byte ({self.end_byte}) cannot be less than start_byte ({self.start_byte})")

    def apply(self, text: str) -> str:
        """Apply edit to text."""
        return text[:self.start_byte] + self.replacement + text[self.end_byte:]


def compute_source_digest(content: str | bytes) -> str:
    """Compute deterministic SHA-256 digest of source content."""
    data = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class PatchPlan:
    """
    Structured plan of source mutations for a single Finding.
    Fixers return a PatchPlan; they never write to the filesystem directly.
    """
    finding_id: str
    rule_id: str
    file_path: str
    source_digest: str
    edits: tuple[SourceEdit, ...]
    expected_postconditions: tuple[str, ...] = ()
    required_validators: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def apply_in_memory(self, original_text: str) -> str:
        """
        Apply edits in reverse order of start_byte to ensure offsets remain valid.
        Validates:
        - offsets within text length
        - no duplicate edit spans
        - no overlapping edit spans
        """
        text_len = len(original_text)
        seen_spans: set[tuple[int, int]] = set()

        for edit in self.edits:
            if edit.end_byte > text_len:
                raise ValueError(
                    f"Edit span [{edit.start_byte}:{edit.end_byte}] exceeds source length ({text_len})"
                )
            span = (edit.start_byte, edit.end_byte)
            if span in seen_spans:
                raise ValueError(f"Duplicate edit span detected: [{edit.start_byte}:{edit.end_byte}]")
            seen_spans.add(span)

        sorted_edits = sorted(self.edits, key=lambda e: (e.start_byte, e.end_byte))
        for i in range(len(sorted_edits) - 1):
            if sorted_edits[i].end_byte > sorted_edits[i + 1].start_byte:
                raise ValueError(
                    f"Overlapping edits detected in PatchPlan for {self.file_path}: "
                    f"[{sorted_edits[i].start_byte}:{sorted_edits[i].end_byte}] overlaps with "
                    f"[{sorted_edits[i + 1].start_byte}:{sorted_edits[i + 1].end_byte}]"
                )

        # Apply from end to start to avoid offset shifting
        result = original_text
        for edit in reversed(sorted_edits):
            result = result[:edit.start_byte] + edit.replacement + result[edit.end_byte:]
        return result


@dataclass(frozen=True)
class FixResult:
    """Outcome of attempting to generate or apply a patch plan."""
    rule_id: str
    file_path: str
    status: FixStatus
    reason: str
    changed: bool = False
    finding_id: str | None = None
    original_digest: str | None = None
    validation_details: dict[str, Any] = field(default_factory=dict)
    diff: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "file_path": self.file_path,
            "status": self.status.value,
            "reason": self.reason,
            "changed": self.changed,
            "finding_id": self.finding_id,
            "original_digest": self.original_digest,
            "validation_details": self.validation_details,
            "diff": self.diff,
        }


@dataclass
class FixAccounting:
    """Granular per-finding fix accounting complying with Phase 5 Step 9."""
    findings_detected: int = 0
    patches_proposed: int = 0
    patches_applied: int = 0
    patches_validated: int = 0
    patches_rejected: int = 0
    skipped_candidates: int = 0
    files_modified: set[str] = field(default_factory=set)

    def record(self, result: FixResult) -> None:
        if result.status is FixStatus.APPLIED:
            self.patches_applied += 1
            self.patches_validated += 1
            if result.changed:
                self.files_modified.add(result.file_path)
        elif result.status in (FixStatus.FAILED_VALIDATION, FixStatus.FAILED_WRITE):
            self.patches_rejected += 1

    @property
    def files_modified_count(self) -> int:
        return len(self.files_modified)

    def to_dict(self) -> dict[str, Any]:
        return {
            "findings_detected": self.findings_detected,
            "patches_proposed": self.patches_proposed,
            "patches_applied": self.patches_applied,
            "patches_validated": self.patches_validated,
            "patches_rejected": self.patches_rejected,
            "skipped_candidates": self.skipped_candidates,
            "files_modified_count": self.files_modified_count,
            "files_modified": sorted(self.files_modified),
        }
