"""Strict, source-preserving rewriters for PY19-HTTP-ROUTE-JSON-001, PY16-FIELD-PARAM-SELECT-001, and PY19-ORM-SQL-CONSTRAINTS-001."""

import ast
import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest

_VALID_PY_IDENTIFIER = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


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


def generate_py_sql_constraints_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Convert _sql_constraints = [('name', 'sql', 'msg')] into declarative models.Constraint attributes."""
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

    has_models_symbol = any(
        isinstance(n, ast.Name) and n.id == "models"
        for n in ast.walk(tree)
    )
    if not has_models_symbol:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="File does not import or reference 'models'; cannot safely emit models.Constraint.",
            finding_id=finding.id,
        )

    target_stmt: ast.Assign | None = None
    target_class: ast.ClassDef | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for stmt in node.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and stmt.lineno == finding.start_line
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                    and stmt.targets[0].id == "_sql_constraints"
                ):
                    target_stmt = stmt
                    target_class = node
                    break
        if target_stmt is not None:
            break

    if target_stmt is None or target_class is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No '_sql_constraints = ...' class assignment found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    if (
        target_stmt.lineno is None
        or target_stmt.col_offset is None
        or target_stmt.end_lineno is None
        or target_stmt.end_col_offset is None
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="AST statement node lacks exact span coordinates.",
            finding_id=finding.id,
        )

    try:
        constraints_val = ast.literal_eval(target_stmt.value)
    except Exception:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="_sql_constraints value is not a static literal list/tuple; requires manual migration.",
            finding_id=finding.id,
        )

    if not isinstance(constraints_val, (list, tuple)) or not constraints_val:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="_sql_constraints must be a non-empty list or tuple of 3-tuples.",
            finding_id=finding.id,
        )

    existing_attrs = {
        t.id
        for s in target_class.body
        if isinstance(s, ast.Assign)
        for t in s.targets
        if isinstance(t, ast.Name)
    }

    lines = original_text.splitlines(keepends=True)
    first_line = lines[target_stmt.lineno - 1]
    indent = first_line[: len(first_line) - len(first_line.lstrip(" \t"))]

    generated_lines: list[str] = []
    seen_attr_names: set[str] = set()
    for item in constraints_val:
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Each _sql_constraints entry must be a 3-tuple (name, sql, message).",
                finding_id=finding.id,
            )
        c_name, c_sql, c_msg = item
        if not (isinstance(c_name, str) and isinstance(c_sql, str) and isinstance(c_msg, str)):
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="_sql_constraints tuple elements must be string literals.",
                finding_id=finding.id,
            )
        clean_name = c_name.strip()
        if not _VALID_PY_IDENTIFIER.match(clean_name):
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Constraint name {c_name!r} is not a valid Python identifier.",
                finding_id=finding.id,
            )
        attr_name = clean_name if clean_name.startswith("_") else f"_{clean_name}"
        if attr_name in existing_attrs or attr_name in seen_attr_names:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Target attribute '{attr_name}' conflicts with an existing class attribute.",
                finding_id=finding.id,
            )
        seen_attr_names.add(attr_name)
        if generated_lines:
            generated_lines.append(f"{indent}{attr_name} = models.Constraint({c_sql!r}, {c_msg!r})")
        else:
            generated_lines.append(f"{attr_name} = models.Constraint({c_sql!r}, {c_msg!r})")

    start_char = _ast_pos_to_char_offset(lines, target_stmt.lineno, target_stmt.col_offset)
    end_char = _ast_pos_to_char_offset(lines, target_stmt.end_lineno, target_stmt.end_col_offset)
    replacement = "\n".join(generated_lines)

    edit = SourceEdit(
        start_byte=start_char,
        end_byte=end_char,
        replacement=replacement,
        description="Convert _sql_constraints to declarative models.Constraint attributes",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("sql_constraints_converted_to_constraint_objects",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )
