"""Transactional fix engine orchestrating safe patch generation, validation, and atomic writes."""

import difflib
import os
from pathlib import Path
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleRegistry
from odoo_migrator.rules.starter_rules import (
    build_starter_evaluator_registry,
    get_starter_rule_registry,
)
from odoo_migrator.rules.engine import RuleEngine
from odoo_migrator.scanners.xml import XmlScanner
from .models import (
    FixAccounting,
    FixResult,
    FixStatus,
    PatchPlan,
    compute_source_digest,
)
from .registry import FixerRegistry
from .rewriters.xml_tree_list import generate_xml_tree_list_patch
from .atomic import atomic_write_text, validate_xml_postconditions
from .git import check_git_clean


def get_default_fixer_registry() -> FixerRegistry:
    """Return FixerRegistry populated with the Phase 5 allowlisted safe fixers."""
    registry = FixerRegistry()
    registry.register("XML18-VIEW-TREE-LIST-001", generate_xml_tree_list_patch)
    return registry


class FixEngine:
    """
    Orchestrates safe automated migrations.
    Enforces the mandatory sequence:
    git clean -> eligibility -> read -> patch -> in-memory trial -> postvalidation -> atomic write -> rescan.
    """

    def __init__(
        self,
        fixer_registry: FixerRegistry | None = None,
        rule_registry: RuleRegistry | None = None,
    ) -> None:
        self.fixers = fixer_registry or get_default_fixer_registry()
        self.rules = rule_registry or get_starter_rule_registry()

    def propose(
        self,
        finding: Finding,
        original_content: str | None = None,
    ) -> tuple[FixResult, PatchPlan | None]:
        """
        Compute a proposed patch without modifying any source files.
        Returns: (FixResult, PatchPlan if applicable)
        """
        rule = self.rules.get(finding.rule_id)
        if not rule:
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_NOT_ALLOWLISTED,
                reason=f"Unknown rule ID '{finding.rule_id}'.",
                finding_id=finding.id,
            ), None

        # Eligibility check against allowlist and lifecycle
        rejection = self.fixers.check_eligibility(rule)
        if rejection:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=rejection.status,
                reason=rejection.reason,
                finding_id=finding.id,
            ), None

        # Read content if not supplied
        if original_content is None:
            try:
                original_content = Path(finding.file_path).read_text(encoding="utf-8")
            except Exception as e:
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.FAILED_WRITE,
                    reason=f"Cannot read file '{finding.file_path}': {e}",
                    finding_id=finding.id,
                ), None

        fixer_fn = self.fixers.get(rule.rule_id)
        if not fixer_fn:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_NOT_ALLOWLISTED,
                reason=f"No fixer function registered for rule '{rule.rule_id}'.",
                finding_id=finding.id,
            ), None

        plan_or_result = fixer_fn(finding, rule, original_content, {})
        if isinstance(plan_or_result, FixResult):
            return plan_or_result, None

        patch_plan: PatchPlan = plan_or_result

        # Validate trial patch in memory
        try:
            candidate_text = patch_plan.apply_in_memory(original_content)
        except Exception as e:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_VALIDATION,
                reason=f"In-memory patch application failed: {e}",
                finding_id=finding.id,
            ), None

        # Validate postconditions
        valid, reason = validate_xml_postconditions(candidate_text, original_content, finding.file_path)
        if not valid:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_VALIDATION,
                reason=reason,
                finding_id=finding.id,
            ), None

        # Rescan in-memory candidate to verify finding disappears
        is_cleared = self._verify_rescan_cleared(finding, candidate_text)
        if not is_cleared:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_VALIDATION,
                reason="Rescan of transformed content still reproduces the original finding.",
                finding_id=finding.id,
            ), None

        # Compute diff
        diff_lines = list(
            difflib.unified_diff(
                original_content.splitlines(keepends=True),
                candidate_text.splitlines(keepends=True),
                fromfile=f"a/{finding.file_path}",
                tofile=f"b/{finding.file_path}",
            )
        )
        diff_text = "".join(diff_lines)

        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.APPLIED,
            reason="Safe patch computed and validated successfully.",
            changed=True,
            finding_id=finding.id,
            original_digest=patch_plan.source_digest,
            diff=diff_text,
        ), patch_plan

    def apply(
        self,
        finding: Finding,
        allow_dirty: bool = False,
        backup_dir: Path | str | None = None,
    ) -> FixResult:
        """
        Apply a safe patch atomically to disk following strict validation.
        Rolls back completely if any validation or write step fails.
        """
        # Git working tree clean check
        is_clean, git_reason = check_git_clean(finding.file_path, allow_dirty=allow_dirty)
        if not is_clean:
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_UNSAFE,
                reason=git_reason,
                finding_id=finding.id,
            )

        # Read current content
        path = Path(finding.file_path)
        if not path.exists():
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_STALE,
                reason=f"File '{finding.file_path}' does not exist on disk.",
                finding_id=finding.id,
            )

        try:
            current_content = path.read_text(encoding="utf-8")
        except Exception as e:
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_WRITE,
                reason=f"Failed to read '{finding.file_path}': {e}",
                finding_id=finding.id,
            )

        # Propose and validate patch
        prop_result, patch_plan = self.propose(finding, original_content=current_content)
        if patch_plan is None:
            return prop_result

        # Transform candidate content
        candidate_content = patch_plan.apply_in_memory(current_content)

        # Optional backup
        if backup_dir:
            try:
                b_dir = Path(backup_dir)
                b_dir.mkdir(parents=True, exist_ok=True)
                b_file = b_dir / f"{path.name}.orig"
                b_file.write_text(current_content, encoding="utf-8")
            except Exception as e:
                return FixResult(
                    rule_id=finding.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.FAILED_WRITE,
                    reason=f"Backup creation failed: {e}",
                    finding_id=finding.id,
                )

        # Atomic replacement
        try:
            atomic_write_text(path, candidate_content)
        except Exception as e:
            return FixResult(
                rule_id=finding.rule_id,
                file_path=finding.file_path,
                status=FixStatus.FAILED_WRITE,
                reason=str(e),
                finding_id=finding.id,
            )

        return FixResult(
            rule_id=finding.rule_id,
            file_path=finding.file_path,
            status=FixStatus.APPLIED,
            reason="Safely applied patch and verified postconditions.",
            changed=True,
            finding_id=finding.id,
            original_digest=patch_plan.source_digest,
            diff=prop_result.diff,
        )

    def _verify_rescan_cleared(self, finding: Finding, candidate_text: str) -> bool:
        """Rescan candidate text to ensure the target finding is resolved and no parse errors arose."""
        try:
            obs_list = XmlScanner.scan_text(
                candidate_text,
                module="custom",
                file=finding.file_path,
                scope=str(finding.scope.value if hasattr(finding.scope, "value") else finding.scope),
            )
            # Re-evaluate with rule engine
            engine = RuleEngine(self.rules, evaluators=build_starter_evaluator_registry())
            new_findings = engine.evaluate(obs_list, None, source_version=16, target_version=19)
            # Ensure the specific finding for this line / rule is gone
            for nf in new_findings:
                if nf.rule_id == finding.rule_id and nf.start_line == finding.start_line:
                    return False
            return True
        except Exception:
            return False

    def run(
        self,
        findings: list[Finding],
        safe: bool = False,
        propose: bool = False,
        allow_dirty: bool = False,
        backup_dir: Path | str | None = None,
    ) -> tuple[list[FixResult], FixAccounting]:
        """
        Execute batch fixing across findings with per-finding accounting.
        """
        accounting = FixAccounting(findings_detected=len(findings))
        results: list[FixResult] = []

        # Deterministic sorting of findings: by file, line, rule
        sorted_findings = sorted(
            findings,
            key=lambda f: (f.file_path, f.start_line, f.rule_id, f.fingerprint),
        )

        # Process per file
        for finding in sorted_findings:
            if propose:
                res, plan = self.propose(finding)
                results.append(res)
                if res.status is FixStatus.APPLIED:
                    accounting.patches_proposed += 1
                    accounting.patches_validated += 1
            elif safe:
                res = self.apply(finding, allow_dirty=allow_dirty, backup_dir=backup_dir)
                results.append(res)
                accounting.record(res)
            else:
                # Neither safe nor propose specified
                results.append(
                    FixResult(
                        rule_id=finding.rule_id,
                        file_path=finding.file_path,
                        status=FixStatus.SKIPPED_UNSAFE,
                        reason="Automated fix requires either '--safe' or '--propose' flag.",
                        finding_id=finding.id,
                    )
                )

        return results, accounting
