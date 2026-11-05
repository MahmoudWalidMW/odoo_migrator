"""Strict, source-preserving rewriter for MAN19-VERSION-PREFIX-001."""

import ast
import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest


def _ast_pos_to_char_offset(lines: list[str], lineno: int, col_offset: int) -> int:
    line_start = sum(len(line) for line in lines[:lineno - 1])
    char_col = len(lines[lineno - 1].encode("utf-8")[:col_offset].decode("utf-8"))
    return line_start + char_col


def _compute_migrated_version(version_str: str, target_version: int = 19) -> str | None:
    """Compute migrated version string prefixed with '{target_version}.0.' or None if ambiguous."""
    prefix = f"{target_version}.0."
    if version_str.startswith(prefix):
        return version_str

    # 5-part or 4-part version starting with major.minor.x (e.g. 16.0.1.0.0 or 16.0.1.0)
    match_prefixed = re.match(r"^(?:1[0-9])\.\d+\.(\d+(?:\.\d+){1,3})$", version_str)
    if match_prefixed:
        return f"{prefix}{match_prefixed.group(1)}"

    # 2-part or 3-part semantic version without Odoo major prefix (e.g. 1.0 or 1.0.0)
    match_short = re.match(r"^(\d+\.\d+(?:\.\d+)?)$", version_str)
    if match_short:
        short_ver = match_short.group(1)
        if re.match(r"^1[0-8]\.0$", short_ver):
            return f"{prefix}1.0.0"
        if short_ver.count(".") == 1:
            return f"{prefix}{short_ver}.0"
        return f"{prefix}{short_ver}"

    # Bare Odoo major version string (e.g. '16' or '17')
    if re.match(r"^1[0-8]$", version_str):
        return f"{prefix}1.0.0"

    return None


def generate_manifest_version_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Generate a source-preserving PatchPlan updating the manifest 'version' prefix to '19.0.'."""
    try:
        tree = ast.parse(original_text)
        manifest_val = ast.literal_eval(original_text)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Manifest cannot be parsed as a valid Python literal dict: {exc}",
            finding_id=finding.id,
        )

    if not isinstance(manifest_val, dict):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason="Manifest root expression is not a dictionary.",
            finding_id=finding.id,
        )

    target_version = int(context.get("target_version", 19))
    expected_prefix = f"{target_version}.0."

    # Find the top-level ast.Dict
    dict_node: ast.Dict | None = None
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Dict):
            dict_node = node.value
            break

    if dict_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Could not locate top-level dictionary AST node in manifest.",
            finding_id=finding.id,
        )

    version_val_node: ast.Constant | None = None
    for key_node, val_node in zip(dict_node.keys, dict_node.values):
        if isinstance(key_node, ast.Constant) and key_node.value == "version":
            if isinstance(val_node, ast.Constant) and isinstance(val_node.value, str):
                version_val_node = val_node
                break

    if version_val_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No string literal 'version' key found in manifest dictionary.",
            finding_id=finding.id,
        )

    current_version = version_val_node.value
    if current_version.startswith(expected_prefix):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason=f"Manifest version '{current_version}' already starts with '{expected_prefix}'.",
            finding_id=finding.id,
        )

    new_version = _compute_migrated_version(current_version, target_version=target_version)
    if not new_version:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot deterministically migrate non-standard version string '{current_version}'.",
            finding_id=finding.id,
        )

    if (
        version_val_node.lineno is None
        or version_val_node.col_offset is None
        or version_val_node.end_lineno is None
        or version_val_node.end_col_offset is None
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Version AST node lacks exact source span coordinates.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    start_char = _ast_pos_to_char_offset(lines, version_val_node.lineno, version_val_node.col_offset)
    end_char = _ast_pos_to_char_offset(lines, version_val_node.end_lineno, version_val_node.end_col_offset)
    raw_literal = original_text[start_char:end_char]

    if len(raw_literal) < 2 or raw_literal[0] not in ("'", '"') or raw_literal[-1] != raw_literal[0]:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Unexpected quote style on version literal: {raw_literal!r}",
            finding_id=finding.id,
        )

    quote_char = raw_literal[0]
    replacement = f"{quote_char}{new_version}{quote_char}"

    edit = SourceEdit(
        start_byte=start_char,
        end_byte=end_char,
        replacement=replacement,
        description=f"Update manifest version from '{current_version}' to '{new_version}'",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("manifest_version_has_target_prefix",),
        required_validators=("manifest_literal_eval", "rescan_clears_finding"),
        metadata={"old_version": current_version, "new_version": new_version},
    )
