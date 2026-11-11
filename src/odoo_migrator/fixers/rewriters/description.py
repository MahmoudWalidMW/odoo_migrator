"""Source-preserving rewriters for module description HTML."""

import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest


_XML_DECLARATION_RE = re.compile(
    r"(?im)^\s*<\?xml\b[^?]*encoding\s*=\s*(['\"]).*?\1\s*\?>[ \t]*(?:\r?\n|$)"
)


def generate_description_xml_declaration_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remove only the XML encoding declaration from description HTML."""
    if "static/description/index.html" not in finding.file_path.replace("\\", "/"):
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_UNSAFE,
                         "Rule is restricted to static/description/index.html.", finding_id=finding.id)
    match = _XML_DECLARATION_RE.search(original_text)
    if not match:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_ALREADY_FIXED,
                         "No XML encoding declaration remains in the description HTML.", finding_id=finding.id)
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(SourceEdit(match.start(), match.end(), "",
                          "Remove XML encoding declaration from module description HTML"),),
        expected_postconditions=("description_has_no_xml_encoding_declaration",),
        required_validators=("rescan_clears_finding",),
    )
