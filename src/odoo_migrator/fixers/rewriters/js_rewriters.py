"""Safe mechanical JavaScript rewriters for Odoo 17+ frontend migrations."""

import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from odoo_migrator.scanners.javascript import JavaScriptScanner
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest

_ODOO_MODULE_PRAGMA_RE = re.compile(r"(?:/\*[\s\S]*?@odoo-module\b|//[^\n]*@odoo-module\b)")
_PATCH_3ARG_LINE_RE = re.compile(
    r"(\bpatch\s*\(\s*[^,()]+?\s*,\s*)(['\"][^'\"\n]+['\"]\s*,\s*)(\{)",
)


def generate_js_missing_odoo_module_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Prepend '/** @odoo-module **/' to ES module JavaScript files for Odoo 17."""
    if _ODOO_MODULE_PRAGMA_RE.search(original_text):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason="File already contains an @odoo-module pragma.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=0,
        end_byte=0,
        replacement="/** @odoo-module **/\n\n",
        description="Prepend '/** @odoo-module **/' header for Odoo 17 JS transpiler",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("js_has_odoo_module_pragma",),
        required_validators=("rescan_clears_finding",),
    )


def generate_js_patch_signature_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remove obsolete string patchName 2nd argument from 3-argument patch(obj, 'name', {...})."""
    target_ctx = finding.target_context or {}
    clean = JavaScriptScanner._code_only(original_text)
    if target_ctx.get("has_this_super") or re.search(r"\bthis\._super\s*\(", clean):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="File uses legacy 'this._super(...)'; migrate method calls to native 'super.<method>(...)' alongside patch().",
            finding_id=finding.id,
        )

    uncommented = JavaScriptScanner._comments_masked(original_text)
    matches = [
        m for m in _PATCH_3ARG_LINE_RE.finditer(uncommented)
        if uncommented.count("\n", 0, m.start()) + 1 == finding.start_line
    ]
    if len(matches) != 1:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot unambiguously locate single 3-argument patch() call on line {finding.start_line}.",
            finding_id=finding.id,
        )

    m = matches[0]
    edit = SourceEdit(
        start_byte=m.start(2),
        end_byte=m.end(2),
        replacement="",
        description="Remove obsolete string patchName 2nd argument from patch() call",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("js_patch_2arg_signature",),
        required_validators=("rescan_clears_finding",),
    )
