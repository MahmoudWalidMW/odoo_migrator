"""Controlled Working-Copy Manual Intervention Ledger.

Rules enforced:
1. Only findings classified as `FixPolicy.MANUAL` in the migration report may
   receive a manual working-copy intervention.
2. Every manual intervention requires a non-empty rationale, exact target/replacement
   (or full replacement content), and is logged in `<campaign_dir>/manual_interventions.json`.
3. The original `Finding` dictionary is permanently preserved inside the ledger
   so it remains visible in the final migration report even after `working_addons/`
   is modified to allow installation testing to continue.
4. Saved manual interventions can be deterministically re-applied after a fresh
   working-copy reset (`reset_working_copy_from_baseline`).
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import difflib
import json
from pathlib import Path
import re
from typing import Any

from odoo_migrator.domain.enums import FixPolicy
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.fixers.atomic import atomic_write_text
from odoo_migrator.fixers.models import compute_source_digest
from odoo_migrator.reporting.json_report import is_protected_reference_tree

from .workspace import WorkspaceManager


@dataclass
class ManualInterventionRecord:
    """Audit record of a controlled manual change applied only to `working_addons/`."""

    intervention_id: str
    finding_fingerprint: str
    rule_id: str
    relative_file: str
    rationale: str
    target_snippet: str
    replacement_snippet: str
    before_digest: str
    after_digest: str
    diff: str
    finding_snapshot: dict[str, Any]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "intervention_id": self.intervention_id,
            "finding_fingerprint": self.finding_fingerprint,
            "rule_id": self.rule_id,
            "relative_file": self.relative_file,
            "rationale": self.rationale,
            "target_snippet": self.target_snippet,
            "replacement_snippet": self.replacement_snippet,
            "before_digest": self.before_digest,
            "after_digest": self.after_digest,
            "diff": self.diff,
            "finding_snapshot": dict(self.finding_snapshot),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ManualInterventionRecord":
        return cls(
            intervention_id=str(data["intervention_id"]),
            finding_fingerprint=str(data["finding_fingerprint"]),
            rule_id=str(data["rule_id"]),
            relative_file=str(data["relative_file"]),
            rationale=str(data["rationale"]),
            target_snippet=str(data["target_snippet"]),
            replacement_snippet=str(data["replacement_snippet"]),
            before_digest=str(data["before_digest"]),
            after_digest=str(data["after_digest"]),
            diff=str(data["diff"]),
            finding_snapshot=dict(data["finding_snapshot"]),
            created_at=str(data["created_at"]),
        )


class ManualInterventionLedger:
    """Manages controlled manual unblocking changes inside `working_addons/`."""

    FORBIDDEN_TEST_SKIP_RE = re.compile(
        r"(\bunittest\.skip(?:If|Unless)?\b|\bself\.skipTest\s*\(|\bpytest\.skip\s*\(|['\"]-standard['\"]|['\"]-at_install['\"](?!.*post_install))"
    )
    TEST_DEF_RE = re.compile(r"^\s*def\s+(test_[a-zA-Z0-9_]+)\s*\(", re.MULTILINE)

    def __init__(self, workspace: WorkspaceManager) -> None:
        self.workspace = workspace
        self.ledger_file = self.workspace.campaign_dir / "manual_interventions.json"

    def load_records(self) -> list[ManualInterventionRecord]:
        if not self.ledger_file.is_file():
            return []
        raw = json.loads(self.ledger_file.read_text(encoding="utf-8"))
        return [ManualInterventionRecord.from_dict(item) for item in raw]

    def _save_records(self, records: list[ManualInterventionRecord]) -> None:
        self.workspace.campaign_dir.mkdir(parents=True, exist_ok=True)
        payload = [r.to_dict() for r in records]
        atomic_write_text(self.ledger_file, json.dumps(payload, indent=2, sort_keys=True) + "\n")

    def apply_and_record(
        self,
        report: MigrationReport,
        finding_fingerprint: str,
        rationale: str,
        target_snippet: str,
        replacement_snippet: str,
    ) -> ManualInterventionRecord:
        """Validate `MANUAL` finding, apply snippet edit to `working_addons/`, and record."""
        if not rationale or not rationale.strip():
            raise ValueError("Manual intervention requires a non-empty rationale.")
        if not target_snippet:
            raise ValueError("Manual intervention requires a non-empty target_snippet.")
        if target_snippet == replacement_snippet:
            raise ValueError("Manual intervention replacement_snippet must differ from target_snippet.")

        matched_finding: Finding | None = None
        for f in report.findings:
            if f.fingerprint == finding_fingerprint:
                matched_finding = f
                break
        if matched_finding is None:
            raise ValueError(
                f"Finding with fingerprint '{finding_fingerprint}' not found in static MigrationReport. "
                "Every manual intervention must correspond to a recorded report finding."
            )
        if matched_finding.fix_policy is not FixPolicy.MANUAL:
            raise PermissionError(
                f"Finding '{matched_finding.rule_id}' has fix_policy='{matched_finding.fix_policy.value}'. "
                "Manual interventions are only permitted for FixPolicy.MANUAL findings; "
                "SAFE_AUTO findings must be fixed by FixEngine."
            )

        module_name = str(
            (matched_finding.metadata or {}).get("module")
            or (matched_finding.target_context or {}).get("source_provider")
            or ""
        ).strip()
        rel_file = self._normalize_rel_path(matched_finding.file_path, module_name=module_name)
        target_file = (self.workspace.working_dir / rel_file).resolve()
        if not target_file.is_relative_to(self.workspace.working_dir.resolve()):
            raise PermissionError(f"Target file escapes working directory: {target_file}")
        if is_protected_reference_tree(target_file):
            raise PermissionError(f"Target file is inside a protected tree: {target_file}")
        if not target_file.is_file():
            raise FileNotFoundError(f"Target file not found in working copy: {target_file}")

        before_text = target_file.read_text(encoding="utf-8")
        if target_snippet not in before_text:
            raise ValueError(f"target_snippet not found in working copy file '{rel_file}'.")
        after_text = before_text.replace(target_snippet, replacement_snippet, 1)

        if "/tests/" in f"/{rel_file}" or Path(rel_file).name.startswith("test_"):
            self._enforce_customer_test_integrity(
                rel_file=rel_file,
                target_snippet=target_snippet,
                replacement_snippet=replacement_snippet,
            )

        diff = "".join(
            difflib.unified_diff(
                before_text.splitlines(keepends=True),
                after_text.splitlines(keepends=True),
                fromfile=f"a/{rel_file}",
                tofile=f"b/{rel_file}",
            )
        )
        atomic_write_text(target_file, after_text)
        self.workspace.commit_working_copy(
            f"Controlled manual intervention for {matched_finding.rule_id} ({finding_fingerprint[:8]})"
        )
        self.workspace.verify_customer_integrity()

        records = self.load_records()
        record = ManualInterventionRecord(
            intervention_id=f"man_{len(records) + 1:03d}_{finding_fingerprint[:8]}",
            finding_fingerprint=finding_fingerprint,
            rule_id=matched_finding.rule_id,
            relative_file=rel_file,
            rationale=rationale.strip(),
            target_snippet=target_snippet,
            replacement_snippet=replacement_snippet,
            before_digest=compute_source_digest(before_text),
            after_digest=compute_source_digest(after_text),
            diff=diff,
            finding_snapshot=matched_finding.to_dict(),
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        records.append(record)
        self._save_records(records)
        return record

    def replay_interventions(self) -> list[str]:
        """Re-apply all recorded manual interventions onto a freshly reset working copy."""
        replayed: list[str] = []
        for rec in self.load_records():
            target_file = (self.workspace.working_dir / rec.relative_file).resolve()
            if not target_file.is_file():
                raise FileNotFoundError(
                    f"Cannot replay manual intervention '{rec.intervention_id}': missing '{rec.relative_file}'"
                )
            content = target_file.read_text(encoding="utf-8")
            if rec.target_snippet in content:
                updated = content.replace(rec.target_snippet, rec.replacement_snippet, 1)
                atomic_write_text(target_file, updated)
                replayed.append(rec.intervention_id)
            elif rec.replacement_snippet in content:
                replayed.append(rec.intervention_id)
            else:
                raise RuntimeError(
                    f"Failed to replay manual intervention '{rec.intervention_id}' on '{rec.relative_file}': "
                    "target snippet no longer matches fresh working copy."
                )
        if replayed:
            self.workspace.commit_working_copy(f"Replay {len(replayed)} recorded manual intervention(s)")
        self.workspace.verify_customer_integrity()
        return replayed

    def _enforce_customer_test_integrity(
        self,
        rel_file: str,
        target_snippet: str,
        replacement_snippet: str,
    ) -> None:
        """Forbid skipping, deleting, or weakening customer test methods or assertions."""
        if self.FORBIDDEN_TEST_SKIP_RE.search(replacement_snippet) and not self.FORBIDDEN_TEST_SKIP_RE.search(target_snippet):
            raise PermissionError(
                f"Forbidden manual intervention in '{rel_file}': never skip or disable customer tests."
            )
        before_defs = set(self.TEST_DEF_RE.findall(target_snippet))
        after_defs = set(self.TEST_DEF_RE.findall(replacement_snippet))
        removed_defs = sorted(before_defs - after_defs)
        if removed_defs:
            raise PermissionError(
                f"Forbidden manual intervention in '{rel_file}': never delete or rename customer test method(s) {removed_defs}."
            )
        before_asserts = len(re.findall(r"\b(?:self\.assert[A-Za-z_]+|assert\s+)", target_snippet))
        after_asserts = len(re.findall(r"\b(?:self\.assert[A-Za-z_]+|assert\s+)", replacement_snippet))
        if before_asserts > 0 and after_asserts < before_asserts:
            raise PermissionError(
                f"Forbidden manual intervention in '{rel_file}': never remove or weaken assertions in customer tests "
                f"(before={before_asserts}, after={after_asserts})."
            )

    def _normalize_rel_path(self, file_path: str, module_name: str = "") -> str:
        p = Path(file_path)
        if p.is_absolute():
            return p.resolve().relative_to(self.workspace.working_dir.resolve()).as_posix()
        direct = self.workspace.working_dir / p
        if not direct.is_file():
            if module_name:
                mod_cand = self.workspace.working_dir / module_name / p
                if mod_cand.is_file():
                    return mod_cand.relative_to(self.workspace.working_dir).as_posix()
            matches = [cand for cand in self.workspace.working_dir.glob(f"*/{p.as_posix()}") if cand.is_file()]
            if len(matches) == 1:
                return matches[0].relative_to(self.workspace.working_dir).as_posix()
        return p.as_posix()
