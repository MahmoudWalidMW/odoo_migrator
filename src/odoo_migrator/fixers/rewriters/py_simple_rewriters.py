"""Strict, source-preserving rewriters for PY19-HTTP-ROUTE-JSON-001 and PY16-FIELD-PARAM-SELECT-001."""

import ast
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest


def _ast_pos_to_char_offset(lines: list[str], lineno: int, col_offset: int) -> int:
    line_start = sum(len(line) for line in lines[:lineno - 1])
    char_col = len(lines[lineno - 1].encode("utf-8")[:col_offset].decode("utf-8"))
    return line_start + char_col


def generate_py_route_json_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace type='json' with type='jsonrpc' in @route / @http.route decorators."""
    try:
        tree = ast.parse(original_text)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Python AST parse failed: {exc}",
            finding_id=finding.id,
        )

    target_val_node: ast.Constant | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.lineno == finding.start_line:
            for kw in node.keywords:
                if (
                    kw.arg == "type"
                    and isinstance(kw.value, ast.Constant)
                    and kw.value.value == "json"
                ):
                    target_val_node = kw.value
                    break
        if target_val_node is not None:
            break

    if target_val_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No @route(type='json') keyword found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    if (
        target_val_node.lineno is None
        or target_val_node.col_offset is None
        or target_val_node.end_lineno is None
        or target_val_node.end_col_offset is None
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="AST node lacks exact span coordinates.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    start_char = _ast_pos_to_char_offset(lines, target_val_node.lineno, target_val_node.col_offset)
    end_char = _ast_pos_to_char_offset(lines, target_val_node.end_lineno, target_val_node.end_col_offset)
    raw_literal = original_text[start_char:end_char]

    if raw_literal not in ("'json'", '"json"'):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Unexpected literal for route type: {raw_literal!r}",
            finding_id=finding.id,
        )

    quote_char = raw_literal[0]
    replacement = f"{quote_char}jsonrpc{quote_char}"

    edit = SourceEdit(
        start_byte=start_char,
        end_byte=end_char,
        replacement=replacement,
        description="Replace route type='json' with type='jsonrpc'",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("route_type_is_jsonrpc",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_field_select_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Rename deprecated 'select=' keyword argument to 'index=' in fields.* declarations."""
    try:
        tree = ast.parse(original_text)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Python AST parse failed: {exc}",
            finding_id=finding.id,
        )

    target_kw: ast.keyword | None = None
    target_call: ast.Call | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and node.lineno == finding.start_line and isinstance(node.value, ast.Call):
            target_call = node.value
            break
        if isinstance(node, ast.Call) and node.lineno == finding.start_line:
            target_call = node
            break

    if target_call is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No field Call node found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    kw_names = {kw.arg for kw in target_call.keywords if kw.arg}
    if "index" in kw_names:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Field call already specifies 'index=' keyword alongside 'select='.",
            finding_id=finding.id,
        )

    for kw in target_call.keywords:
        if kw.arg == "select":
            target_kw = kw
            break

    if target_kw is None or target_kw.lineno is None or target_kw.col_offset is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No 'select=' keyword argument found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    start_char = _ast_pos_to_char_offset(lines, target_kw.lineno, target_kw.col_offset)
    end_char = start_char + len("select")

    if original_text[start_char:end_char] != "select":
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Expected 'select' at offset {start_char}, found {original_text[start_char:end_char]!r}.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=start_char,
        end_byte=end_char,
        replacement="index",
        description="Rename field keyword parameter 'select' to 'index'",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("field_select_renamed_to_index",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )
