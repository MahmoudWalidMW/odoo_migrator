"""Read-only idempotence validator verifying zero applicable safe fixes remain."""

from pathlib import Path
from typing import Any

from odoo_migrator.domain.enums import FixPolicy, FixRisk
from odoo_migrator.domain.finding import Finding
from odoo_migrator.fixers.engine import FixEngine, get_default_fixer_registry
from odoo_migrator.fixers.models import FixStatus
from odoo_migrator.fixers.registry import SAFE_FIX_ALLOWLIST
from odoo_migrator.rules.starter_rules import get_starter_rule_registry
from .models import ValidationCategory, ValidationIssue, ValidationSeverity


def check_idempotence(
    findings: list[Finding],
    addons_paths: list[str | Path] | None = None,
    module_roots: dict[str, Path] | None = None,
    *,
    target_index: Any = None,
    project_context: dict[str, Any] | None = None,
    source_version: int = 16,
    target_version: int = 19,
) -> list[ValidationIssue]:
    """
    Run safe fix planner in proposal mode against the provided findings.
    
    Expected:
    0 applicable safe patches -> pass (empty list of issues).
    >= 1 applicable safe patch -> fail (returns ValidationIssue for each applicable patch).
    
    Guarantees ZERO disk writes. Git clean status is NOT required.
    """
    issues: list[ValidationIssue] = []
    fix_engine = FixEngine(
        fixer_registry=get_default_fixer_registry(),
        rule_registry=get_starter_rule_registry(),
        target_index=target_index,
        project_context=project_context,
        source_version=source_version,
        target_version=target_version,
    )

    module_map = module_roots or {}

    for finding in findings:
        # Only evaluate rules matching safe-fix eligibility
        if finding.rule_id not in SAFE_FIX_ALLOWLIST:
            continue
        if finding.fix_policy is not FixPolicy.SAFE_AUTO:
            continue
        if finding.fix_risk is not FixRisk.MECHANICAL:
            continue

        # Resolve file location
        target_path: Path | None = None
        f_mod = finding.metadata.get("module") if finding.metadata else None
        if f_mod and f_mod in module_map and finding.file_path:
            candidate = module_map[f_mod] / finding.file_path
            if candidate.exists():
                target_path = candidate
        if (target_path is None or not target_path.exists()) and finding.file_path and "/" in finding.file_path:
            mod_name, rel_path = finding.file_path.split("/", 1)
            if mod_name in module_map:
                target_path = module_map[mod_name] / rel_path
        if target_path is None or not target_path.exists():
            direct_path = Path(finding.file_path)
            if direct_path.exists():
                target_path = direct_path

        original_content: str | None = None
        if target_path and target_path.exists() and target_path.is_file():
            try:
                original_content = target_path.read_text(encoding="utf-8")
            except Exception:
                pass

        fix_result, patch_plan = fix_engine.propose(finding, original_content=original_content)

        if fix_result.status == FixStatus.APPLIED and patch_plan is not None:
            if patch_plan.edits:
                issues.append(
                    ValidationIssue(
                        file_path=finding.file_path,
                        line=finding.start_line,
                        column=None,
                        category=ValidationCategory.IDEMPOTENCE,
                        severity=ValidationSeverity.ERROR,
                        code="IDEMPOTENCE_SAFE_PATCH_APPLICABLE",
                        message=(
                            f"Idempotence violation: rule '{finding.rule_id}' has an applicable "
                            f"safe fix ({len(patch_plan.edits)} edits) on an already-migrated tree."
                        ),
                        context={
                            "rule_id": finding.rule_id,
                            "finding_id": finding.id,
                            "diff": fix_result.diff,
                        },
                    )
                )

    return issues
