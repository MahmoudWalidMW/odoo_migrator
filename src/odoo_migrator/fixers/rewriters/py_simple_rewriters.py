"""Strict, source-preserving rewriters for PY19-HTTP-ROUTE-JSON-001, PY16-FIELD-PARAM-SELECT-001, and PY19-ORM-SQL-CONSTRAINTS-001."""

import ast
import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest

_VALID_PY_IDENTIFIER = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def generate_py_stock_quant_apply_inventory_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Add Odoo 19's optional date argument and forward it to super()."""
    try:
        tree = ast.parse(original_text)
    except Exception as exc:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_UNSAFE,
                         f"Python AST parse failed: {exc}", finding_id=finding.id)

    target = next(
        (node for node in ast.walk(tree)
         if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
         and node.name == "_apply_inventory" and node.lineno == finding.start_line),
        None,
    )
    if target is None or len(target.args.posonlyargs) + len(target.args.args) != 1:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_STALE,
                         "_apply_inventory signature is already migrated or differs from the expected legacy form.",
                         finding_id=finding.id)

    lines = original_text.splitlines(keepends=True)
    def_start = _ast_pos_to_char_offset(lines, target.lineno, target.col_offset)
    def_line_end = sum(len(line) for line in lines[:target.lineno])
    def_text = original_text[def_start:def_line_end]
    signature = re.search(r"def\s+_apply_inventory\s*\(\s*self\s*\)\s*:", def_text)
    if not signature:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Could not identify the legacy _apply_inventory signature.", finding_id=finding.id)

    edits = [SourceEdit(
        start_byte=def_start + signature.start(),
        end_byte=def_start + signature.end(),
        replacement="def _apply_inventory(self, date=None):",
        description="Accept Odoo 19's optional inventory date",
    )]
    super_call = next(
        (node for node in ast.walk(target)
         if isinstance(node, ast.Call)
         and isinstance(node.func, ast.Attribute)
         and node.func.attr == "_apply_inventory"
         and not node.args and not node.keywords),
        None,
    )
    if super_call is None or super_call.end_col_offset is None or super_call.col_offset is None:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Could not identify the super()._apply_inventory() call.", finding_id=finding.id)
    call_start = _ast_pos_to_char_offset(lines, super_call.lineno, super_call.col_offset)
    call_end = _ast_pos_to_char_offset(lines, super_call.end_lineno, super_call.end_col_offset)
    call_text = original_text[call_start:call_end]
    if not call_text.endswith("()"):
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Unexpected super()._apply_inventory() call shape.", finding_id=finding.id)
    edits.append(SourceEdit(
        start_byte=call_end - 2,
        end_byte=call_end,
        replacement="(date)",
        description="Forward inventory date to the Odoo 19 implementation",
    ))
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("stock_quant_inventory_signature_updated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_stock_quant_inventory_move_values_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Migrate stock.quant's legacy ``out`` argument to Odoo 19 package args."""
    try:
        tree = ast.parse(original_text)
    except Exception as exc:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_UNSAFE,
                         f"Python AST parse failed: {exc}", finding_id=finding.id)
    target = next(
        (node for node in ast.walk(tree)
         if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
         and node.name == "_get_inventory_move_values" and node.lineno == finding.start_line),
        None,
    )
    if target is None:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_STALE,
                         "Inventory move helper is already migrated or not found.", finding_id=finding.id)
    lines = original_text.splitlines(keepends=True)
    start = _ast_pos_to_char_offset(lines, target.lineno, target.col_offset)
    line_end = sum(len(line) for line in lines[:target.lineno])
    header = original_text[start:line_end]
    match = re.search(
        r"def\s+_get_inventory_move_values\s*\(\s*self\s*,\s*qty\s*,\s*location_id\s*,\s*location_dest_id\s*,\s*out\s*=\s*False\s*\)\s*:",
        header,
    )
    if not match:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_STALE,
                         "Legacy out signature not found.", finding_id=finding.id)
    edits = [SourceEdit(
        start_byte=start + match.start(),
        end_byte=start + match.end(),
        replacement="def _get_inventory_move_values(self, qty, location_id, location_dest_id, package_id=False, package_dest_id=False):",
        description="Migrate inventory move package arguments",
    )]
    for node in ast.walk(target):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "_get_inventory_move_values":
            continue
        call_start = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
        call_end = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
        call_text = original_text[call_start:call_end]
        replacement = None
        suffix_len = 0
        if len(node.args) == 4 and not node.keywords and call_text.endswith(", out)"):
            replacement = ", package_id, package_dest_id)"
            suffix_len = len(", out)")
        elif not node.args and {kw.arg for kw in node.keywords} >= {
            "qty", "location_id", "location_dest_id", "out"
        } and "out=out" in call_text:
            replacement = call_text.replace("out=out", "package_id=package_id, package_dest_id=package_dest_id")
            suffix_len = len(call_text)
        if replacement is None:
            continue
        edits.append(SourceEdit(
            start_byte=call_end - suffix_len,
            end_byte=call_end,
            replacement=replacement,
            description="Forward Odoo 19 package arguments",
        ))
        break
    if len(edits) != 2:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Could not identify the legacy super() call.", finding_id=finding.id)
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("stock_quant_inventory_move_signature_updated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def _ast_pos_to_char_offset(lines: list[str], lineno: int, col_offset: int) -> int:
    line_start = sum(len(line) for line in lines[:lineno - 1])
    char_col = len(lines[lineno - 1].encode("utf-8")[:col_offset].decode("utf-8"))
    return line_start + char_col


def generate_py_account_report_get_lines_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Add Odoo 17+ 'warnings=None' parameter to account.report._get_lines and forward it to super()."""
    try:
        tree = ast.parse(original_text)
    except Exception as exc:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_UNSAFE,
                         f"Python AST parse failed: {exc}", finding_id=finding.id)

    target = next(
        (node for node in ast.walk(tree)
         if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
         and node.name == "_get_lines" and node.lineno == finding.start_line),
        None,
    )
    if target is None:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_STALE,
                         "_get_lines not found in AST at finding line.", finding_id=finding.id)

    arg_names = [a.arg for a in target.args.posonlyargs + target.args.args]
    if "warnings" in arg_names or "warnings" in [a.arg for a in target.args.kwonlyargs]:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_STALE,
                         "_get_lines already has warnings parameter.", finding_id=finding.id)

    lines = original_text.splitlines(keepends=True)
    def_start = _ast_pos_to_char_offset(lines, target.lineno, target.col_offset)
    def_line_end = sum(len(line) for line in lines[:target.lineno])
    def_text = original_text[def_start:def_line_end]

    sig_match = re.search(r"def\s+_get_lines\s*\([^)]*\)\s*:", def_text)
    if not sig_match:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Could not parse _get_lines definition signature.", finding_id=finding.id)

    sig_full = sig_match.group(0)
    sig_close_idx = sig_full.rfind(")")
    new_sig = sig_full[:sig_close_idx].rstrip() + ", warnings=None" + sig_full[sig_close_idx:]

    edits = [SourceEdit(
        start_byte=def_start + sig_match.start(),
        end_byte=def_start + sig_match.end(),
        replacement=new_sig,
        description="Add warnings=None to account.report._get_lines signature",
    )]

    # Locate super()._get_lines(...) or super(Class, self)._get_lines(...) call
    super_call = next(
        (node for node in ast.walk(target)
         if isinstance(node, ast.Call)
         and isinstance(node.func, ast.Attribute)
         and node.func.attr == "_get_lines"),
        None,
    )
    if super_call and super_call.end_col_offset is not None and super_call.col_offset is not None:
        call_start = _ast_pos_to_char_offset(lines, super_call.lineno, super_call.col_offset)
        call_end = _ast_pos_to_char_offset(lines, super_call.end_lineno, super_call.end_col_offset)
        call_text = original_text[call_start:call_end]
        close_paren_idx = call_text.rfind(")")
        if close_paren_idx != -1:
            inner_args = call_text[call_text.find("(") + 1:close_paren_idx].strip()
            if "warnings" not in inner_args:
                new_call = call_text[:close_paren_idx].rstrip()
                if inner_args:
                    new_call += ", warnings=warnings"
                else:
                    new_call += "warnings=warnings"
                new_call += call_text[close_paren_idx:]
                edits.append(SourceEdit(
                    start_byte=call_start,
                    end_byte=call_end,
                    replacement=new_call,
                    description="Forward warnings to super()._get_lines()",
                ))

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("account_report_get_lines_signature_updated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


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


def generate_py_field_param_bool_string_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace string literals ('True'/'False'/'1'/'0') in boolean field parameters with True/False."""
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
    boolean_params = {"required", "readonly", "store", "index", "copy", "tracking", "company_dependent", "manual"}

    for node in ast.walk(tree):
        call_node: ast.Call | None = None
        if isinstance(node, ast.Assign) and node.lineno == finding.start_line and isinstance(node.value, ast.Call):
            call_node = node.value
        elif isinstance(node, ast.AnnAssign) and node.lineno == finding.start_line and isinstance(node.value, ast.Call):
            call_node = node.value
        elif isinstance(node, ast.Call) and node.lineno == finding.start_line:
            call_node = node

        if call_node is not None:
            for kw in call_node.keywords:
                if (
                    kw.arg in boolean_params
                    and isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, str)
                    and kw.value.value.strip() in ("True", "False", "1", "0")
                ):
                    target_kw = kw
                    break
        if target_kw is not None:
            break

    if target_kw is None:
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and getattr(node, "lineno", None) == finding.start_line:
                if (
                    node.arg in boolean_params
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                    and node.value.value.strip() in ("True", "False", "1", "0")
                ):
                    target_kw = node
                    break

    if target_kw is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No string boolean keyword found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    val_node = target_kw.value
    raw_val = val_node.value.strip()
    replacement = "True" if raw_val in ("True", "1") else "False"

    lines = original_text.splitlines(keepends=True)
    start_char = _ast_pos_to_char_offset(lines, val_node.lineno, val_node.col_offset)
    end_char = _ast_pos_to_char_offset(lines, val_node.end_lineno, val_node.end_col_offset)

    actual_source = original_text[start_char:end_char]
    if raw_val not in actual_source:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Source snippet '{actual_source}' does not contain expected literal '{raw_val}'.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=start_char,
        end_byte=end_char,
        replacement=replacement,
        description=f"Replace '{actual_source}' with boolean {replacement} for parameter '{target_kw.arg}'",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("field_param_is_boolean",),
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


KNOWN_ODOO19_MODEL_RENAMES: dict[str, str] = {
    "stock.quant.package": "stock.package",
    "procurement.group": "stock.reference",
    "account.analytic.group": "account.analytic.plan",
    "hr.contract": "hr.version",
}

KNOWN_ODOO19_RELATED_RENAMES: dict[str, str] = {
    "employee_id.contract_id": "employee_id.version_id",
}


def generate_py_model_rename_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remap known renamed Odoo 19 models in _inherit, fields, or expressions."""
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

    target_stmt: ast.stmt | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.stmt) and node.lineno == finding.start_line:
            target_stmt = node
            break

    if target_stmt is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No statement found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    target_index = context.get("target_index")
    edits: list[SourceEdit] = []

    for sub in ast.walk(target_stmt):
        if (
            isinstance(sub, ast.Constant)
            and isinstance(sub.value, str)
            and sub.value in KNOWN_ODOO19_MODEL_RENAMES
            and sub.lineno is not None
            and sub.col_offset is not None
            and sub.end_lineno is not None
            and sub.end_col_offset is not None
        ):
            old_model = sub.value
            new_model = KNOWN_ODOO19_MODEL_RENAMES[old_model]
            if target_index is not None and not target_index.has_model(new_model):
                continue
            start_char = _ast_pos_to_char_offset(lines, sub.lineno, sub.col_offset)
            end_char = _ast_pos_to_char_offset(lines, sub.end_lineno, sub.end_col_offset)
            raw_lit = original_text[start_char:end_char]
            quote = "'" if raw_lit.startswith("'") else '"'
            edits.append(
                SourceEdit(
                    start_byte=start_char,
                    end_byte=end_char,
                    replacement=f"{quote}{new_model}{quote}",
                    description=f"Remap model '{old_model}' to Odoo 19 '{new_model}'",
                )
            )
        elif (
            isinstance(sub, ast.Constant)
            and isinstance(sub.value, str)
            and sub.value in KNOWN_ODOO19_RELATED_RENAMES
            and sub.lineno is not None
            and sub.col_offset is not None
            and sub.end_lineno is not None
            and sub.end_col_offset is not None
        ):
            old_rel = sub.value
            new_rel = KNOWN_ODOO19_RELATED_RENAMES[old_rel]
            start_char = _ast_pos_to_char_offset(lines, sub.lineno, sub.col_offset)
            end_char = _ast_pos_to_char_offset(lines, sub.end_lineno, sub.end_col_offset)
            raw_lit = original_text[start_char:end_char]
            quote = "'" if raw_lit.startswith("'") else '"'
            edits.append(
                SourceEdit(
                    start_byte=start_char,
                    end_byte=end_char,
                    replacement=f"{quote}{new_rel}{quote}",
                    description=f"Remap related field path '{old_rel}' to '{new_rel}'",
                )
            )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Missing model has no known 1-to-1 Odoo 19 model rename; requires manual migration.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("model_reference_remapped",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_name_get_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Convert standard name_get(self) methods into _compute_display_name(self)."""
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

    target_func: ast.FunctionDef | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.lineno == finding.start_line:
            target_func = node
            break

    if target_func is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No function definition found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    if target_func.name == "_compute_display_name":
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason="Method is already named _compute_display_name.",
            finding_id=finding.id,
        )

    if target_func.name != "name_get":
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"Expected 'name_get' at line {finding.start_line}, found {target_func.name!r}.",
            finding_id=finding.id,
        )

    if (
        len(target_func.args.args) != 1
        or target_func.args.args[0].arg != "self"
        or target_func.args.posonlyargs
        or target_func.args.kwonlyargs
        or target_func.args.vararg is not None
        or target_func.args.kwarg is not None
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="name_get has non-standard parameters; requires manual migration.",
            finding_id=finding.id,
        )

    for sub in ast.walk(target_func):
        if isinstance(sub, ast.Call):
            if isinstance(sub.func, ast.Name) and sub.func.id == "super":
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_AMBIGUOUS,
                    reason="name_get calls super(); requires manual review.",
                    finding_id=finding.id,
                )
            if isinstance(sub.func, ast.Attribute) and sub.func.attr == "name_get":
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_AMBIGUOUS,
                    reason="name_get delegates to another name_get() call; requires manual review.",
                    finding_id=finding.id,
                )

    lines = original_text.splitlines(keepends=True)
    def_line_start = sum(len(l) for l in lines[: target_func.lineno - 1])
    def_line = lines[target_func.lineno - 1]
    name_idx = def_line.find("def name_get")
    if name_idx == -1:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot locate 'def name_get' header on target line.",
            finding_id=finding.id,
        )

    edits: list[SourceEdit] = [
        SourceEdit(
            start_byte=def_line_start + name_idx,
            end_byte=def_line_start + name_idx + len("def name_get"),
            replacement="def _compute_display_name",
            description="Rename def name_get to def _compute_display_name",
        )
    ]

    body_stmts = list(target_func.body)
    if (
        body_stmts
        and isinstance(body_stmts[0], ast.Expr)
        and isinstance(body_stmts[0].value, ast.Constant)
        and isinstance(body_stmts[0].value.value, str)
    ):
        body_stmts = body_stmts[1:]

    # Pattern A: return [(rec.id, <expr>) for rec in self]
    if (
        len(body_stmts) == 1
        and isinstance(body_stmts[0], ast.Return)
        and isinstance(body_stmts[0].value, ast.ListComp)
    ):
        ret_stmt = body_stmts[0]
        comp = ret_stmt.value
        if (
            len(comp.generators) == 1
            and not comp.generators[0].ifs
            and not comp.generators[0].is_async
            and isinstance(comp.generators[0].target, ast.Name)
            and isinstance(comp.generators[0].iter, ast.Name)
            and comp.generators[0].iter.id == "self"
            and isinstance(comp.elt, ast.Tuple)
            and len(comp.elt.elts) == 2
        ):
            loop_var = comp.generators[0].target.id
            elt_id, elt_name = comp.elt.elts
            if (
                isinstance(elt_id, ast.Attribute)
                and isinstance(elt_id.value, ast.Name)
                and elt_id.value.id == loop_var
                and elt_id.attr == "id"
                and ret_stmt.lineno is not None
                and ret_stmt.col_offset is not None
                and ret_stmt.end_lineno is not None
                and ret_stmt.end_col_offset is not None
            ):
                elt_src = ast.get_source_segment(original_text, elt_name)
                if elt_src:
                    ret_line = lines[ret_stmt.lineno - 1]
                    stmt_indent = ret_line[: len(ret_line) - len(ret_line.lstrip(" \t"))]
                    start_c = _ast_pos_to_char_offset(lines, ret_stmt.lineno, ret_stmt.col_offset)
                    end_c = _ast_pos_to_char_offset(lines, ret_stmt.end_lineno, ret_stmt.end_col_offset)
                    replacement = (
                        f"for {loop_var} in self:\n"
                        f"{stmt_indent}    {loop_var}.display_name = {elt_src}"
                    )
                    edits.append(
                        SourceEdit(
                            start_byte=start_c,
                            end_byte=end_c,
                            replacement=replacement,
                            description="Convert list comprehension return to display_name assignment loop",
                        )
                    )
                    return PatchPlan(
                        finding_id=finding.id,
                        rule_id=rule.rule_id,
                        file_path=finding.file_path,
                        source_digest=compute_source_digest(original_text),
                        edits=tuple(edits),
                        expected_postconditions=("name_get_converted_to_compute_display_name",),
                        required_validators=("python_ast_parse", "rescan_clears_finding"),
                    )

    # Pattern B: res = [] ; for rec in self: ... res.append((rec.id, <expr>)) ; return res
    if len(body_stmts) == 3:
        init_stmt, for_stmt, ret_stmt = body_stmts
        if (
            isinstance(init_stmt, ast.Assign)
            and len(init_stmt.targets) == 1
            and isinstance(init_stmt.targets[0], ast.Name)
            and isinstance(init_stmt.value, ast.List)
            and len(init_stmt.value.elts) == 0
            and isinstance(for_stmt, ast.For)
            and isinstance(for_stmt.target, ast.Name)
            and isinstance(for_stmt.iter, ast.Name)
            and for_stmt.iter.id == "self"
            and not for_stmt.orelse
            and isinstance(ret_stmt, ast.Return)
            and isinstance(ret_stmt.value, ast.Name)
            and ret_stmt.value.id == init_stmt.targets[0].id
        ):
            acc_var = init_stmt.targets[0].id
            loop_var = for_stmt.target.id
            append_pairs: list[tuple[ast.Expr, ast.AST]] = []
            has_inner_return = False
            acc_name_refs = 0

            for sub in ast.walk(for_stmt):
                if isinstance(sub, ast.Return):
                    has_inner_return = True
                if isinstance(sub, ast.Name) and sub.id == acc_var:
                    acc_name_refs += 1
                if (
                    isinstance(sub, ast.Expr)
                    and isinstance(sub.value, ast.Call)
                    and isinstance(sub.value.func, ast.Attribute)
                    and isinstance(sub.value.func.value, ast.Name)
                    and sub.value.func.value.id == acc_var
                    and sub.value.func.attr == "append"
                    and len(sub.value.args) == 1
                    and not sub.value.keywords
                    and isinstance(sub.value.args[0], ast.Tuple)
                    and len(sub.value.args[0].elts) == 2
                ):
                    elt_id, elt_name = sub.value.args[0].elts
                    if (
                        isinstance(elt_id, ast.Attribute)
                        and isinstance(elt_id.value, ast.Name)
                        and elt_id.value.id == loop_var
                        and elt_id.attr == "id"
                    ):
                        append_pairs.append((sub, elt_name))

            if (
                not has_inner_return
                and append_pairs
                and acc_name_refs == len(append_pairs)
                and init_stmt.lineno is not None
                and init_stmt.end_lineno is not None
                and ret_stmt.lineno is not None
                and ret_stmt.end_lineno is not None
            ):
                init_line_start = sum(len(l) for l in lines[: init_stmt.lineno - 1])
                init_line_end = sum(len(l) for l in lines[: init_stmt.end_lineno])
                edits.append(
                    SourceEdit(
                        start_byte=init_line_start,
                        end_byte=init_line_end,
                        replacement="",
                        description=f"Remove accumulator initialization '{acc_var} = []'",
                    )
                )

                for app_stmt, elt_name in append_pairs:
                    elt_src = ast.get_source_segment(original_text, elt_name)
                    if (
                        not elt_src
                        or app_stmt.lineno is None
                        or app_stmt.col_offset is None
                        or app_stmt.end_lineno is None
                        or app_stmt.end_col_offset is None
                    ):
                        return FixResult(
                            rule_id=rule.rule_id,
                            file_path=finding.file_path,
                            status=FixStatus.SKIPPED_AMBIGUOUS,
                            reason="Cannot extract source segment for display_name expression.",
                            finding_id=finding.id,
                        )
                    app_start = _ast_pos_to_char_offset(lines, app_stmt.lineno, app_stmt.col_offset)
                    app_end = _ast_pos_to_char_offset(lines, app_stmt.end_lineno, app_stmt.end_col_offset)
                    edits.append(
                        SourceEdit(
                            start_byte=app_start,
                            end_byte=app_end,
                            replacement=f"{loop_var}.display_name = {elt_src}",
                            description=f"Replace {acc_var}.append((id, val)) with {loop_var}.display_name = val",
                        )
                    )

                ret_line_start = sum(len(l) for l in lines[: ret_stmt.lineno - 1])
                ret_line_end = sum(len(l) for l in lines[: ret_stmt.end_lineno])
                if ret_line_start > 0 and ret_line_end == len(original_text) and not original_text.endswith("\n"):
                    ret_line_start -= 1
                edits.append(
                    SourceEdit(
                        start_byte=ret_line_start,
                        end_byte=ret_line_end,
                        replacement="",
                        description=f"Remove accumulator return 'return {acc_var}'",
                    )
                )

                return PatchPlan(
                    finding_id=finding.id,
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    source_digest=compute_source_digest(original_text),
                    edits=tuple(edits),
                    expected_postconditions=("name_get_converted_to_compute_display_name",),
                    required_validators=("python_ast_parse", "rescan_clears_finding"),
                )

    return FixResult(
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        status=FixStatus.SKIPPED_AMBIGUOUS,
        reason="name_get body does not match a standard deterministic loop/comprehension pattern; requires manual migration.",
        finding_id=finding.id,
    )


_DOMAIN_ATTR_MAP: dict[str, str] = {
    "AND": "Domain.AND",
    "OR": "Domain.OR",
    "TRUE_DOMAIN": "Domain.TRUE",
    "FALSE_DOMAIN": "Domain.FALSE",
}


def generate_py_osv_import_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Migrate deprecated odoo.osv / odoo.osv.expression imports to odoo.fields.Domain."""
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

    target_import: ast.ImportFrom | ast.Import | None = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.ImportFrom, ast.Import)) and node.lineno == finding.start_line:
            target_import = node
            break

    if target_import is None or target_import.lineno is None or target_import.end_lineno is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No odoo.osv import found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    imp_line_start = sum(len(l) for l in lines[: target_import.lineno - 1])
    imp_line_end = sum(len(l) for l in lines[: target_import.end_lineno])
    imp_line_text = lines[target_import.lineno - 1]
    indent = imp_line_text[: len(imp_line_text) - len(imp_line_text.lstrip(" \t"))]

    # Collect all Name and Attribute nodes outside target_import
    other_names: list[ast.Name] = []
    other_attrs: list[ast.Attribute] = []
    has_domain_imported = False
    for node in ast.walk(tree):
        if node is target_import:
            continue
        if isinstance(node, ast.ImportFrom):
            for al in node.names:
                if (al.asname or al.name) == "Domain":
                    has_domain_imported = True
        elif isinstance(node, ast.Name):
            if not (target_import.lineno <= (node.lineno or 0) <= target_import.end_lineno):
                other_names.append(node)
        elif isinstance(node, ast.Attribute):
            if not (target_import.lineno <= (node.lineno or 0) <= target_import.end_lineno):
                other_attrs.append(node)

    imported_local_names = [al.asname or al.name for al in target_import.names]
    used_names = {n.id for n in other_names}

    # Case 1: Unused import (e.g. `from odoo.osv import osv` or unused `OR`)
    if not any(name in used_names for name in imported_local_names):
        edit = SourceEdit(
            start_byte=imp_line_start,
            end_byte=imp_line_end,
            replacement="",
            description="Remove unused deprecated odoo.osv import",
        )
        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=(edit,),
            expected_postconditions=("osv_import_migrated",),
            required_validators=("python_ast_parse", "rescan_clears_finding"),
        )

    # Case 2: `from odoo.osv import expression`
    if (
        isinstance(target_import, ast.ImportFrom)
        and target_import.module == "odoo.osv"
        and len(target_import.names) == 1
        and target_import.names[0].name == "expression"
        and target_import.names[0].asname is None
    ):
        expr_name_nodes = [n for n in other_names if n.id == "expression"]
        expr_attr_nodes = [
            a for a in other_attrs
            if isinstance(a.value, ast.Name)
            and a.value.id == "expression"
            and isinstance(a.ctx, ast.Load)
            and a.attr in _DOMAIN_ATTR_MAP
        ]
        if len(expr_attr_nodes) == len(expr_name_nodes) and expr_attr_nodes:
            edits: list[SourceEdit] = [
                SourceEdit(
                    start_byte=imp_line_start,
                    end_byte=imp_line_end,
                    replacement="" if has_domain_imported else f"{indent}from odoo.fields import Domain\n",
                    description="Replace 'from odoo.osv import expression' with 'from odoo.fields import Domain'",
                )
            ]
            for attr_node in expr_attr_nodes:
                if (
                    attr_node.lineno is None
                    or attr_node.col_offset is None
                    or attr_node.end_lineno is None
                    or attr_node.end_col_offset is None
                ):
                    return FixResult(
                        rule_id=rule.rule_id,
                        file_path=finding.file_path,
                        status=FixStatus.SKIPPED_AMBIGUOUS,
                        reason="Attribute node lacks exact span coordinates.",
                        finding_id=finding.id,
                    )
                s_off = _ast_pos_to_char_offset(lines, attr_node.lineno, attr_node.col_offset)
                e_off = _ast_pos_to_char_offset(lines, attr_node.end_lineno, attr_node.end_col_offset)
                edits.append(
                    SourceEdit(
                        start_byte=s_off,
                        end_byte=e_off,
                        replacement=_DOMAIN_ATTR_MAP[attr_node.attr],
                        description=f"Replace expression.{attr_node.attr} with {_DOMAIN_ATTR_MAP[attr_node.attr]}",
                    )
                )
            return PatchPlan(
                finding_id=finding.id,
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                source_digest=compute_source_digest(original_text),
                edits=tuple(edits),
                expected_postconditions=("osv_import_migrated",),
                required_validators=("python_ast_parse", "rescan_clears_finding"),
            )

    # Case 3: `from odoo.osv.expression import AND, OR, TRUE_DOMAIN, FALSE_DOMAIN, NEGATIVE_TERM_OPERATORS`
    allowed_symbols = set(_DOMAIN_ATTR_MAP.keys()) | {"NEGATIVE_TERM_OPERATORS"}
    if (
        isinstance(target_import, ast.ImportFrom)
        and target_import.module == "odoo.osv.expression"
        and all(al.asname is None and al.name in allowed_symbols for al in target_import.names)
    ):
        imported_set = {al.name for al in target_import.names}
        domain_syms = imported_set & set(_DOMAIN_ATTR_MAP.keys())
        matching_name_nodes = [n for n in other_names if n.id in domain_syms]
        if any(not isinstance(n.ctx, ast.Load) for n in matching_name_nodes):
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Imported odoo.osv.expression symbol is reassigned locally; requires manual review.",
                finding_id=finding.id,
            )

        new_imports: list[str] = []
        if domain_syms and not has_domain_imported:
            new_imports.append(f"{indent}from odoo.fields import Domain\n")
        if "NEGATIVE_TERM_OPERATORS" in imported_set and "NEGATIVE_TERM_OPERATORS" in used_names:
            new_imports.append(
                f"{indent}from odoo.orm.domains import NEGATIVE_CONDITION_OPERATORS as NEGATIVE_TERM_OPERATORS\n"
            )

        edits = [
            SourceEdit(
                start_byte=imp_line_start,
                end_byte=imp_line_end,
                replacement="".join(new_imports),
                description="Migrate odoo.osv.expression import to odoo.fields.Domain",
            )
        ]
        for n_node in matching_name_nodes:
            if (
                n_node.lineno is None
                or n_node.col_offset is None
                or n_node.end_lineno is None
                or n_node.end_col_offset is None
            ):
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_AMBIGUOUS,
                    reason="Name node lacks exact span coordinates.",
                    finding_id=finding.id,
                )
            s_off = _ast_pos_to_char_offset(lines, n_node.lineno, n_node.col_offset)
            e_off = _ast_pos_to_char_offset(lines, n_node.end_lineno, n_node.end_col_offset)
            edits.append(
                SourceEdit(
                    start_byte=s_off,
                    end_byte=e_off,
                    replacement=_DOMAIN_ATTR_MAP[n_node.id],
                    description=f"Replace {n_node.id} with {_DOMAIN_ATTR_MAP[n_node.id]}",
                )
            )

        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=tuple(edits),
            expected_postconditions=("osv_import_migrated",),
            required_validators=("python_ast_parse", "rescan_clears_finding"),
        )

    return FixResult(
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        status=FixStatus.SKIPPED_AMBIGUOUS,
        reason="odoo.osv import uses non-standard symbols requiring manual migration to odoo.fields.Domain.",
        finding_id=finding.id,
    )


def generate_py_api_multi_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remove removed @api.multi decorator from functions."""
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

    lines = original_text.splitlines(keepends=True)
    target_dec: ast.AST | None = None

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node_start = getattr(node, "lineno", 0)
            node_end = getattr(node, "end_lineno", node_start)
            min_dec_line = min((getattr(d, "lineno", node_start) for d in node.decorator_list), default=node_start)
            if min_dec_line <= finding.start_line <= node_end or node_start == finding.start_line:
                for dec in node.decorator_list:
                    def _get_name(n: ast.AST) -> str:
                        if isinstance(n, ast.Name): return n.id
                        if isinstance(n, ast.Attribute): return f"{_get_name(n.value)}.{n.attr}"
                        if isinstance(n, ast.Call): return _get_name(n.func)
                        return ""
                    if _get_name(dec) in ("api.multi", "multi"):
                        target_dec = dec
                        break
        if target_dec is not None:
            break

    if target_dec is None or target_dec.lineno is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No @api.multi decorator found near line {finding.start_line}.",
            finding_id=finding.id,
        )

    line_start = _ast_pos_to_char_offset(lines, target_dec.lineno, 0)
    next_newline = original_text.find("\n", line_start)
    line_end = len(original_text) if next_newline == -1 else next_newline + 1

    edit = SourceEdit(
        start_byte=line_start,
        end_byte=line_end,
        replacement="",
        description="Remove deprecated @api.multi decorator",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("api_multi_decorator_removed",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_decimal_precision_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Migrate removed decimal_precision imports and dp.get_precision(...) calls."""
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

    target_import: ast.ImportFrom | ast.Import | None = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.ImportFrom, ast.Import)) and node.lineno == finding.start_line:
            target_import = node
            break

    if target_import is None or target_import.lineno is None or target_import.end_lineno is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No decimal_precision import found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    aliases: set[str] = set()
    if isinstance(target_import, ast.Import):
        for alias in target_import.names:
            if alias.name in ("odoo.addons.decimal_precision", "decimal_precision") or alias.name.startswith("odoo.addons.decimal_precision."):
                aliases.add(alias.asname or alias.name)
    elif isinstance(target_import, ast.ImportFrom):
        for alias in target_import.names:
            if target_import.module == "odoo.addons" and alias.name == "decimal_precision":
                aliases.add(alias.asname or alias.name)
            elif target_import.module in ("odoo.addons.decimal_precision", "decimal_precision"):
                aliases.add(alias.asname or alias.name)

    lines = original_text.splitlines(keepends=True)
    imp_line_start = sum(len(l) for l in lines[: target_import.lineno - 1])
    imp_line_end = sum(len(l) for l in lines[: target_import.end_lineno])

    edits: list[SourceEdit] = []
    unsafe_usage = False

    for node in ast.walk(tree):
        if node is target_import:
            continue
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "get_precision":
                val = func.value
                val_name = ""
                if isinstance(val, ast.Name):
                    val_name = val.id
                elif isinstance(val, ast.Attribute):
                    parts: list[str] = []
                    curr: ast.AST = val
                    while isinstance(curr, ast.Attribute):
                        parts.append(curr.attr)
                        curr = curr.value
                    if isinstance(curr, ast.Name):
                        parts.append(curr.id)
                    val_name = ".".join(reversed(parts))

                if val_name in aliases:
                    if node.args and len(node.args) >= 1:
                        first_arg = node.args[0]
                        if (
                            first_arg.lineno is not None
                            and first_arg.col_offset is not None
                            and first_arg.end_lineno is not None
                            and first_arg.end_col_offset is not None
                            and node.lineno is not None
                            and node.col_offset is not None
                            and node.end_lineno is not None
                            and node.end_col_offset is not None
                        ):
                            arg_start = _ast_pos_to_char_offset(lines, first_arg.lineno, first_arg.col_offset)
                            arg_end = _ast_pos_to_char_offset(lines, first_arg.end_lineno, first_arg.end_col_offset)
                            arg_text = original_text[arg_start:arg_end]
                            call_start = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
                            call_end = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
                            edits.append(
                                SourceEdit(
                                    start_byte=call_start,
                                    end_byte=call_end,
                                    replacement=arg_text,
                                    description=f"Replace {val_name}.get_precision({arg_text}) with {arg_text}",
                                )
                            )
                        else:
                            unsafe_usage = True
                    else:
                        unsafe_usage = True

    for node in ast.walk(tree):
        if node is target_import:
            continue
        if isinstance(node, ast.Name) and node.id in aliases:
            if node.lineno is not None and node.col_offset is not None:
                node_offset = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
                if not any(e.start_byte <= node_offset < e.end_byte for e in edits):
                    unsafe_usage = True
                    break

    if unsafe_usage:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="decimal_precision alias has complex or unsupported non-get_precision usage.",
            finding_id=finding.id,
        )

    edits.append(
        SourceEdit(
            start_byte=imp_line_start,
            end_byte=imp_line_end,
            replacement="",
            description="Remove deprecated decimal_precision import",
        )
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("decimal_precision_migrated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_warning_exception_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Migrate removed Warning exception from odoo.exceptions to UserError."""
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

    target_import: ast.ImportFrom | ast.Import | None = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.ImportFrom, ast.Import)) and node.lineno == finding.start_line:
            target_import = node
            break

    if target_import is None or target_import.lineno is None or target_import.end_lineno is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No Warning import found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    warning_alias = "Warning"
    has_user_error = False
    if isinstance(target_import, ast.ImportFrom):
        for al in target_import.names:
            if al.name == "Warning":
                warning_alias = al.asname or al.name
            elif (al.asname or al.name) == "UserError":
                has_user_error = True

    lines = original_text.splitlines(keepends=True)
    imp_line_start = sum(len(l) for l in lines[: target_import.lineno - 1])
    imp_line_end = sum(len(l) for l in lines[: target_import.end_lineno])
    imp_line_text = original_text[imp_line_start:imp_line_end]

    edits: list[SourceEdit] = []
    warning_is_used = False

    for node in ast.walk(tree):
        if node is target_import:
            continue
        if isinstance(node, ast.Name) and node.id == warning_alias:
            warning_is_used = True
            if (
                node.lineno is not None
                and node.col_offset is not None
                and node.end_lineno is not None
                and node.end_col_offset is not None
            ):
                n_start = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
                n_end = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
                edits.append(
                    SourceEdit(
                        start_byte=n_start,
                        end_byte=n_end,
                        replacement="UserError",
                        description=f"Replace {warning_alias} with UserError",
                    )
                )

    if isinstance(target_import, ast.ImportFrom):
        if warning_is_used:
            if has_user_error:
                new_imp = re.sub(rf'(,\s*{warning_alias}\b|\b{warning_alias}\s*,\s*)', '', imp_line_text)
            else:
                new_imp = re.sub(rf'\b{warning_alias}\b', 'UserError', imp_line_text)
            edits.append(
                SourceEdit(
                    start_byte=imp_line_start,
                    end_byte=imp_line_end,
                    replacement=new_imp,
                    description="Update odoo.exceptions import to UserError",
                )
            )
        else:
            if len(target_import.names) == 1:
                edits.append(
                    SourceEdit(
                        start_byte=imp_line_start,
                        end_byte=imp_line_end,
                        replacement="",
                        description="Remove unused Warning import",
                    )
                )
            else:
                new_imp = re.sub(rf'(,\s*{warning_alias}\b|\b{warning_alias}\s*,\s*)', '', imp_line_text)
                edits.append(
                    SourceEdit(
                        start_byte=imp_line_start,
                        end_byte=imp_line_end,
                        replacement=new_imp,
                        description="Remove unused Warning from import",
                    )
                )
    else:
        edits.append(
            SourceEdit(
                start_byte=imp_line_start,
                end_byte=imp_line_end,
                replacement="",
                description="Remove Warning import",
            )
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("warning_exception_migrated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def _extract_model_from_node(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.List, ast.Tuple)):
        res = []
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                res.append(elt.value)
        return res
    return []


def generate_py_stock_valuation_layer_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Safely neutralize classes inheriting or defining removed model stock.valuation.layer."""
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

    lines = original_text.splitlines(keepends=True)

    def _has_svl(cls_node: ast.ClassDef) -> bool:
        for item in cls_node.body:
            if isinstance(item, ast.Assign):
                for tgt in item.targets:
                    if isinstance(tgt, ast.Name) and tgt.id in ("_inherit", "_name"):
                        models = _extract_model_from_node(item.value)
                        if "stock.valuation.layer" in models:
                            return True
        return False

    target_class: ast.ClassDef | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            start = min([d.lineno for d in node.decorator_list] + [node.lineno])
            end = node.end_lineno or node.lineno
            if start <= finding.start_line <= end and _has_svl(node):
                target_class = node
                break

    if target_class is None:
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and _has_svl(node):
                target_class = node
                break

    if target_class is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No class definition extending stock.valuation.layer found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    start_lineno = min([d.lineno for d in target_class.decorator_list] + [target_class.lineno])
    end_lineno = target_class.end_lineno or target_class.lineno

    class_lines = lines[start_lineno - 1 : end_lineno]
    banner = (
        "# ==============================================================================\n"
        "# [CRITICAL MANUAL ACTION REQUIRED - HIGH PRIORITY]\n"
        "# Model 'stock.valuation.layer' was removed in Odoo 19.\n"
        "# This class was temporarily neutralized to allow server startup and DB restore.\n"
        "# YOU MUST MANUALLY MIGRATE THIS LOGIC:\n"
        "# 1. Valuation is now natively tracked on 'stock.move' (fields 'value', 'remaining_value').\n"
        "# 2. Move any custom fields or calculation methods directly to 'stock.move'.\n"
        "# 3. Replace any SQL queries referencing 'stock_valuation_layer' with 'stock_move'.\n"
        "# 4. Remove this neutralized block once manual migration is complete.\n"
        "# ==============================================================================\n"
    )
    commented_lines = []
    for line in class_lines:
        if line.strip():
            commented_lines.append(f"# {line}")
        else:
            commented_lines.append(line)

    replacement = banner + "".join(commented_lines)
    start_char = sum(len(lines[i]) for i in range(start_lineno - 1))
    end_char = sum(len(lines[i]) for i in range(end_lineno))

    edit = SourceEdit(
        start_byte=start_char,
        end_byte=end_char,
        replacement=replacement,
        description="[CRITICAL MANUAL ACTION REQUIRED] Neutralized stock.valuation.layer to unblock startup. Valuation logic MUST be manually migrated to stock.move.",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("class_neutralized_cleanly",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


MOVED_TOOLS_SYMBOLS: frozenset[str] = frozenset({
    "email_re",
    "email_escape_char",
    "email_split_tuples",
    "email_addr_escapes_re",
    "mail_header_msgid_re",
})


def generate_py_tools_email_re_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Migrate removed email_re (and unexported mail regexes) from odoo.tools to odoo.tools.mail or remove if unused."""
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

    lines = original_text.splitlines(keepends=True)

    # 1. Check for ImportFrom (e.g. from odoo.tools import email_re)
    target_import: ast.ImportFrom | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "odoo.tools":
            start = node.lineno
            end = node.end_lineno or node.lineno
            if start <= finding.start_line <= end and any(al.name in MOVED_TOOLS_SYMBOLS for al in node.names):
                target_import = node
                break

    if target_import is not None and target_import.lineno is not None and target_import.end_lineno is not None:
        target_aliases = {
            al.name: (al.asname or al.name)
            for al in target_import.names
            if al.name in MOVED_TOOLS_SYMBOLS
        }

        # Check if any target alias is used in the module outside the target import
        used_syms: set[str] = set()
        for node in ast.walk(tree):
            if node is target_import:
                continue
            if isinstance(node, ast.Name):
                node_line = node.lineno or 0
                if target_import.lineno <= node_line <= target_import.end_lineno:
                    continue
                for sym_name, alias_name in target_aliases.items():
                    if node.id == alias_name:
                        used_syms.add(sym_name)

        imp_line_start = sum(len(l) for l in lines[: target_import.lineno - 1])
        imp_line_end = sum(len(l) for l in lines[: target_import.end_lineno])
        imp_text = original_text[imp_line_start:imp_line_end]
        first_line = lines[target_import.lineno - 1]
        indent = first_line[: len(first_line) - len(first_line.lstrip(" \t"))]

        edits: list[SourceEdit] = []

        if len(target_import.names) == len(target_aliases):
            if not used_syms:
                edits.append(
                    SourceEdit(
                        start_byte=imp_line_start,
                        end_byte=imp_line_end,
                        replacement="",
                        description="Remove unused deprecated odoo.tools import",
                    )
                )
            else:
                new_import_parts = []
                for al in target_import.names:
                    if al.name in used_syms:
                        if al.asname:
                            new_import_parts.append(f"{al.name} as {al.asname}")
                        else:
                            new_import_parts.append(al.name)
                replacement = f"{indent}from odoo.tools.mail import {', '.join(new_import_parts)}\n"
                edits.append(
                    SourceEdit(
                        start_byte=imp_line_start,
                        end_byte=imp_line_end,
                        replacement=replacement,
                        description="Migrate import from odoo.tools to odoo.tools.mail",
                    )
                )
        else:
            def _remove_symbols(text: str, sym_names: set[str]) -> str:
                res = text
                text_lines = res.splitlines(keepends=True)
                if len(text_lines) > 1:
                    filtered = []
                    for line in text_lines:
                        clean = re.sub(r"#.*$", "", line).strip()
                        matched = False
                        for sym in sym_names:
                            if re.fullmatch(rf"{sym}(\s+as\s+\w+)?\s*,?", clean):
                                matched = True
                                break
                        if not matched:
                            filtered.append(line)
                    candidate = "".join(filtered)
                    try:
                        ast.parse(candidate)
                        res = candidate
                    except Exception:
                        pass
                for sym in sym_names:
                    pattern = rf"(\s*,\s*{sym}(\s+as\s+\w+)?\b|\b{sym}(\s+as\s+\w+)?\s*,\s*)"
                    res = re.sub(pattern, "", res)
                return res

            new_imp = _remove_symbols(imp_text, set(target_aliases.keys()))

            if used_syms:
                mail_parts = []
                for sym in sorted(used_syms):
                    alias = target_aliases[sym]
                    if alias != sym:
                        mail_parts.append(f"{sym} as {alias}")
                    else:
                        mail_parts.append(sym)
                new_imp = f"{indent}from odoo.tools.mail import {', '.join(mail_parts)}\n" + new_imp

            edits.append(
                SourceEdit(
                    start_byte=imp_line_start,
                    end_byte=imp_line_end,
                    replacement=new_imp,
                    description="Remove unexported symbol from odoo.tools import and import from odoo.tools.mail if used",
                )
            )

        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=tuple(edits),
            expected_postconditions=("tools_email_re_migrated",),
            required_validators=("python_ast_parse", "rescan_clears_finding"),
        )

    # 2. Check for Attribute access (e.g. tools.email_re or odoo.tools.email_re)
    target_attr: ast.Attribute | None = None
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in MOVED_TOOLS_SYMBOLS
            and node.lineno == finding.start_line
        ):
            target_attr = node
            break

    if (
        target_attr is not None
        and target_attr.lineno is not None
        and target_attr.col_offset is not None
        and target_attr.end_lineno is not None
        and target_attr.end_col_offset is not None
    ):
        start_char = _ast_pos_to_char_offset(lines, target_attr.lineno, target_attr.col_offset)
        end_char = _ast_pos_to_char_offset(lines, target_attr.end_lineno, target_attr.end_col_offset)
        raw_expr = original_text[start_char:end_char]
        if raw_expr in ("tools.email_re", "odoo.tools.email_re"):
            replacement = raw_expr.replace(f".{target_attr.attr}", f".mail.{target_attr.attr}")
            edit = SourceEdit(
                start_byte=start_char,
                end_byte=end_char,
                replacement=replacement,
                description=f"Replace '{raw_expr}' with '{replacement}'",
            )
            return PatchPlan(
                finding_id=finding.id,
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                source_digest=compute_source_digest(original_text),
                edits=(edit,),
                expected_postconditions=("tools_email_re_migrated",),
                required_validators=("python_ast_parse", "rescan_clears_finding"),
            )

    return FixResult(
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        status=FixStatus.SKIPPED_STALE,
        reason=f"No odoo.tools import or attribute access found at line {finding.start_line}.",
        finding_id=finding.id,
    )


def _safe_literal(node: ast.AST | None) -> Any:
    if node is None:
        return None
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def generate_py_uom_category_field_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Neutralize obsolete product_uom_category_id / uom category related fields or strip category_id domains."""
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

    lines = original_text.splitlines(keepends=True)

    target_assign: ast.Assign | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            start = node.lineno
            end = node.end_lineno or node.lineno
            if start <= finding.start_line <= end:
                target_assign = node
                break

    if target_assign is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No field assignment found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    target_names = [t.id for t in target_assign.targets if isinstance(t, ast.Name)]
    is_category_field = any(name == "product_uom_category_id" for name in target_names)

    call_node: ast.Call | None = target_assign.value if isinstance(target_assign.value, ast.Call) else None
    domain_kw: ast.keyword | None = None
    if call_node:
        for kw in call_node.keywords:
            val = _safe_literal(kw.value)
            if kw.arg == "related":
                if isinstance(val, str) and ("category_id" in val or "uom.category" in val):
                    is_category_field = True
            elif kw.arg == "comodel_name":
                if val == "uom.category":
                    is_category_field = True
            elif kw.arg == "domain":
                if isinstance(val, (str, list)) and "category_id" in str(val):
                    domain_kw = kw
        if not is_category_field and call_node.args and _safe_literal(call_node.args[0]) == "uom.category":
            is_category_field = True

    # Case 1: Obsolete category field
    if is_category_field:
        start_lineno = target_assign.lineno
        end_lineno = target_assign.end_lineno or target_assign.lineno
        start_char = sum(len(lines[i]) for i in range(start_lineno - 1))
        end_char = sum(len(lines[i]) for i in range(end_lineno))

        assign_lines = lines[start_lineno - 1 : end_lineno]
        commented = []
        for line in assign_lines:
            if line.strip():
                indent_len = len(line) - len(line.lstrip())
                indent = line[:indent_len]
                rest = line[indent_len:]
                commented.append(f"{indent}# [Odoo 19 Migration: removed uom.category] {rest}")
            else:
                commented.append(line)
        replacement = "".join(commented)

        edit = SourceEdit(
            start_byte=start_char,
            end_byte=end_char,
            replacement=replacement,
            description="Comment out obsolete uom category related field",
        )
        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=(edit,),
            expected_postconditions=("uom_category_field_neutralized",),
            required_validators=("python_ast_parse", "rescan_clears_finding"),
        )

    # Case 2: Strip category_id domain parameter
    if domain_kw is not None and domain_kw.lineno is not None and domain_kw.end_lineno is not None:
        kw_start = _ast_pos_to_char_offset(lines, domain_kw.lineno, domain_kw.col_offset)
        kw_end = _ast_pos_to_char_offset(lines, domain_kw.end_lineno, domain_kw.end_col_offset)

        trailing = original_text[kw_end:]
        m_comma = re.match(r"^[ \t]*,[ \t]*\r?\n?", trailing)
        if m_comma:
            end_char = kw_end + m_comma.end()
            start_char = kw_start
        else:
            leading = original_text[:kw_start]
            m_lead = re.search(r",[ \t]*\r?\n?[ \t]*$", leading)
            if m_lead:
                start_char = m_lead.start()
                end_char = kw_end
            else:
                start_char = kw_start
                end_char = kw_end

        edit = SourceEdit(
            start_byte=start_char,
            end_byte=end_char,
            replacement="",
            description="Remove obsolete category_id domain parameter from uom field",
        )
        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=(edit,),
            expected_postconditions=("uom_domain_stripped",),
            required_validators=("python_ast_parse", "rescan_clears_finding"),
        )

    return FixResult(
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        status=FixStatus.SKIPPED_AMBIGUOUS,
        reason=f"Unable to safely determine patch pattern for field at line {finding.start_line}.",
        finding_id=finding.id,
    )


def generate_py_method_clear_caches_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """
    Replace deprecated/removed BaseModel.clear_caches() with env.registry.clear_cache().
    In Odoo 19 (and 18), BaseModel.clear_caches() is removed.
    """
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

    lines = original_text.splitlines(keepends=True)
    target_call: ast.Call | None = None

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "clear_caches"
            and node.lineno == finding.start_line
        ):
            target_call = node
            break

    if target_call is None:
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "clear_caches"
                and abs(node.lineno - finding.start_line) <= 1
            ):
                target_call = node
                break

    if target_call is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No clear_caches() call found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    caller_expr = ast.unparse(target_call.func.value).strip()
    args_items = [ast.unparse(a).strip() for a in target_call.args]
    if target_call.keywords:
        args_items.extend(f"{kw.arg}={ast.unparse(kw.value).strip()}" for kw in target_call.keywords if kw.arg)
    args_str = ", ".join(args_items)

    if caller_expr == "self":
        replacement = f"self.env.registry.clear_cache({args_str})"
    elif caller_expr.startswith("self.env[") or caller_expr.startswith("self.env.") or caller_expr == "self.env":
        replacement = f"self.env.registry.clear_cache({args_str})"
    else:
        replacement = f"{caller_expr}.env.registry.clear_cache({args_str})"

    start_byte = _ast_pos_to_char_offset(lines, target_call.lineno, target_call.col_offset)
    end_byte = _ast_pos_to_char_offset(lines, target_call.end_lineno, target_call.end_col_offset)

    edit = SourceEdit(
        start_byte=start_byte,
        end_byte=end_byte,
        replacement=replacement,
        description=f"Replace '{original_text[start_byte:end_byte]}' with '{replacement}'",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("clear_caches_replaced",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_payslip_contract_id_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """
    Replace renamed 'contract_id' with 'version_id' in hr.payslip methods,
    specifically in @api.depends('contract_id', ...) and method bodies.
    """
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

    lines = original_text.splitlines(keepends=True)
    target_fn: ast.FunctionDef | None = None

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.FunctionDef)
            and (node.lineno == finding.start_line or abs(node.lineno - finding.start_line) <= 5)
        ):
            target_fn = node
            break

    if target_fn is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No function found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    edits: list[SourceEdit] = []

    # 1. Look for @api.depends args
    for deco in target_fn.decorator_list:
        if isinstance(deco, ast.Call) and getattr(deco.func, "attr", None) == "depends":
            for arg in deco.args:
                if (
                    isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and (arg.value == "contract_id" or arg.value.startswith("contract_id."))
                ):
                    old_val = arg.value
                    new_val = old_val.replace("contract_id", "version_id", 1)
                    s = _ast_pos_to_char_offset(lines, arg.lineno, arg.col_offset)
                    e = _ast_pos_to_char_offset(lines, arg.end_lineno, arg.end_col_offset)
                    raw_quote = original_text[s:e]
                    quote = "'" if raw_quote.startswith("'") else '"'
                    edits.append(
                        SourceEdit(
                            start_byte=s,
                            end_byte=e,
                            replacement=f"{quote}{new_val}{quote}",
                            description=f"Rename @api.depends('{old_val}') to '{new_val}' on hr.payslip",
                        )
                    )

    # 2. Look for contract_id attribute accesses inside the function body
    for sub in ast.walk(target_fn):
        if (
            isinstance(sub, ast.Attribute)
            and sub.attr == "contract_id"
            and sub.lineno is not None
            and sub.col_offset is not None
        ):
            # verify base is a variable name like self or record or slip or line
            base_name = getattr(sub.value, "id", None)
            if base_name in ("self", "record", "rec", "line", "slip", "payslip"):
                # replace .contract_id with .version_id
                # Calculate offset of .contract_id attribute
                sub_s = _ast_pos_to_char_offset(lines, sub.lineno, sub.col_offset)
                sub_e = _ast_pos_to_char_offset(lines, sub.end_lineno, sub.end_col_offset)
                sub_slice = original_text[sub_s:sub_e]
                if sub_slice.endswith("contract_id"):
                    attr_s = sub_e - len("contract_id")
                    edits.append(
                        SourceEdit(
                            start_byte=attr_s,
                            end_byte=sub_e,
                            replacement="version_id",
                            description=f"Rename '{base_name}.contract_id' to '{base_name}.version_id' on hr.payslip",
                        )
                    )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No 'contract_id' occurrences found to patch in target function.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("payslip_contract_id_replaced",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


_STOCK_QTY_ATTR_MAP: dict[str, str] = {
    "qty_done": "quantity",
    "reserved_uom_qty": "quantity_product_uom",
    "quantity_done": "quantity",
}


def generate_py_renamed_field_path_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remap renamed core fields in @api.depends(...) and related='...' paths."""
    from odoo_migrator.migration_knowledge.remaps_v19 import remap_field_path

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

    lines = original_text.splitlines(keepends=True)
    edits: list[SourceEdit] = []

    # Extract model_name from finding evidence if present
    model_name = None
    for ev in (finding.evidence or ()):
        meta = getattr(ev, "metadata", None) or getattr(ev, "details", None) or {}
        if isinstance(meta, dict) and "model" in meta:
            model_name = meta["model"]
            break

    target_node: ast.AST | None = None
    best_dist = 999
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.Assign, ast.AnnAssign)):
            node_lines = [node.lineno]
            if isinstance(node, ast.FunctionDef):
                node_lines.extend(d.lineno for d in node.decorator_list if hasattr(d, "lineno"))
            dist = min(abs(l - finding.start_line) for l in node_lines if l is not None)
            if dist < best_dist:
                best_dist = dist
                target_node = node

    scope_nodes = [target_node] if (target_node is not None and best_dist <= 5) else [tree]

    for scope in scope_nodes:
        for node in ast.walk(scope):
            # 1. @api.depends(...) arguments
            if isinstance(node, ast.Call):
                func_name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
                if func_name in {"depends", "onchange", "constrains"}:
                    for arg in node.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            new_path, _ = remap_field_path(arg.value, model_name)
                            if new_path != arg.value and arg.lineno is not None and arg.col_offset is not None:
                                s = _ast_pos_to_char_offset(lines, arg.lineno, arg.col_offset)
                                e = _ast_pos_to_char_offset(lines, arg.end_lineno, arg.end_col_offset)
                                raw = original_text[s:e]
                                quote = "'" if raw.startswith("'") else '"'
                                edits.append(
                                    SourceEdit(
                                        start_byte=s,
                                        end_byte=e,
                                        replacement=f"{quote}{new_path}{quote}",
                                        description=f"Remap @api.depends('{arg.value}') to '{new_path}'",
                                    )
                                )

            # 2. related='...' in field declarations
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "related" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        new_path, _ = remap_field_path(kw.value.value, model_name)
                        if new_path != kw.value.value and kw.value.lineno is not None and kw.value.col_offset is not None:
                            s = _ast_pos_to_char_offset(lines, kw.value.lineno, kw.value.col_offset)
                            e = _ast_pos_to_char_offset(lines, kw.value.end_lineno, kw.value.end_col_offset)
                            raw = original_text[s:e]
                            quote = "'" if raw.startswith("'") else '"'
                            edits.append(
                                SourceEdit(
                                    start_byte=s,
                                    end_byte=e,
                                    replacement=f"{quote}{new_path}{quote}",
                                    description=f"Remap related='{kw.value.value}' to '{new_path}'",
                                )
                            )

    unique_edits: list[SourceEdit] = []
    seen_starts: set[int] = set()
    for edit in edits:
        if edit.start_byte not in seen_starts:
            seen_starts.add(edit.start_byte)
            unique_edits.append(edit)

    if not unique_edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No renamed field paths found to patch around line {finding.start_line}.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(unique_edits),
        expected_postconditions=("api_depends_renamed_path_replaced",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_stock_move_line_qty_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace renamed qty fields (.qty_done, .reserved_uom_qty, .quantity_done) on stock moves/lines."""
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

    lines = original_text.splitlines(keepends=True)
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", None)
        if lineno is not None and abs(lineno - finding.start_line) <= 1:
            # Attribute access: e.g. line.qty_done -> line.quantity
            if isinstance(node, ast.Attribute) and node.attr in _STOCK_QTY_ATTR_MAP:
                new_attr = _STOCK_QTY_ATTR_MAP[node.attr]
                s = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
                e = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
                raw = original_text[s:e]
                if raw.endswith(node.attr):
                    attr_start = e - len(node.attr)
                    edits.append(
                        SourceEdit(
                            start_byte=attr_start,
                            end_byte=e,
                            replacement=new_attr,
                            description=f"Rename '{node.attr}' to '{new_attr}' on stock move/line",
                        )
                    )

            # Subscript access: vals['qty_done'] -> vals['quantity']
            elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
                val = node.slice.value
                if val in _STOCK_QTY_ATTR_MAP and node.slice.lineno is not None and node.slice.col_offset is not None:
                    new_key = _STOCK_QTY_ATTR_MAP[val]
                    s = _ast_pos_to_char_offset(lines, node.slice.lineno, node.slice.col_offset)
                    e = _ast_pos_to_char_offset(lines, node.slice.end_lineno, node.slice.end_col_offset)
                    raw = original_text[s:e]
                    quote = "'" if raw.startswith("'") else '"'
                    edits.append(
                        SourceEdit(
                            start_byte=s,
                            end_byte=e,
                            replacement=f"{quote}{new_key}{quote}",
                            description=f"Rename dict key '{val}' to '{new_key}'",
                        )
                    )

            # Call: vals.get('qty_done') -> vals.get('quantity')
            elif isinstance(node, ast.Call):
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and arg.value in _STOCK_QTY_ATTR_MAP and arg.lineno is not None and arg.col_offset is not None:
                        new_val = _STOCK_QTY_ATTR_MAP[arg.value]
                        s = _ast_pos_to_char_offset(lines, arg.lineno, arg.col_offset)
                        e = _ast_pos_to_char_offset(lines, arg.end_lineno, arg.end_col_offset)
                        raw = original_text[s:e]
                        quote = "'" if raw.startswith("'") else '"'
                        edits.append(
                            SourceEdit(
                                start_byte=s,
                                end_byte=e,
                                replacement=f"{quote}{new_val}{quote}",
                                description=f"Rename dict key arg '{arg.value}' to '{new_val}'",
                            )
                        )

    unique_edits: list[SourceEdit] = []
    seen_starts: set[int] = set()
    for edit in edits:
        if edit.start_byte not in seen_starts:
            seen_starts.add(edit.start_byte)
            unique_edits.append(edit)

    if not unique_edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No stock qty attribute/subscript found to patch around line {finding.start_line}.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(unique_edits),
        expected_postconditions=("stock_move_line_qty_renamed",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_purchase_order_line_uom_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace renamed 'product_uom' with 'product_uom_id' on purchase/sale order lines."""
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

    lines = original_text.splitlines(keepends=True)
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", None)
        if lineno is not None and abs(lineno - finding.start_line) <= 1:
            # Attribute access: line.product_uom -> line.product_uom_id
            if isinstance(node, ast.Attribute) and node.attr == "product_uom":
                s = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
                e = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
                raw = original_text[s:e]
                if raw.endswith("product_uom"):
                    attr_start = e - len("product_uom")
                    edits.append(
                        SourceEdit(
                            start_byte=attr_start,
                            end_byte=e,
                            replacement="product_uom_id",
                            description="Rename 'product_uom' to 'product_uom_id' on order line",
                        )
                    )

            # Subscript access: vals['product_uom'] -> vals['product_uom_id']
            elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
                if node.slice.value == "product_uom" and node.slice.lineno is not None and node.slice.col_offset is not None:
                    s = _ast_pos_to_char_offset(lines, node.slice.lineno, node.slice.col_offset)
                    e = _ast_pos_to_char_offset(lines, node.slice.end_lineno, node.slice.end_col_offset)
                    raw = original_text[s:e]
                    quote = "'" if raw.startswith("'") else '"'
                    edits.append(
                        SourceEdit(
                            start_byte=s,
                            end_byte=e,
                            replacement=f"{quote}product_uom_id{quote}",
                            description="Rename dict key 'product_uom' to 'product_uom_id'",
                        )
                    )

    unique_edits: list[SourceEdit] = []
    seen_starts: set[int] = set()
    for edit in edits:
        if edit.start_byte not in seen_starts:
            seen_starts.add(edit.start_byte)
            unique_edits.append(edit)

    if not unique_edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No 'product_uom' attribute/subscript found to patch around line {finding.start_line}.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(unique_edits),
        expected_postconditions=("purchase_order_line_uom_renamed",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_ir_sequence_get_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Rewrite deprecated self.env['ir.sequence'].get(...) to .next_by_code(...)."""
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

    lines = original_text.splitlines(keepends=True)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.lineno is not None
            and abs(node.lineno - finding.start_line) <= 5
            and node.func.lineno is not None
            and node.func.col_offset is not None
            and node.func.end_lineno is not None
            and node.func.end_col_offset is not None
        ):
            s = _ast_pos_to_char_offset(lines, node.func.lineno, node.func.col_offset)
            e = _ast_pos_to_char_offset(lines, node.func.end_lineno, node.func.end_col_offset)
            raw = original_text[s:e]
            if raw.endswith(".get") and "ir.sequence" in raw:
                edit = SourceEdit(
                    start_byte=e - 3,
                    end_byte=e,
                    replacement="next_by_code",
                    description="Replace deprecated ir.sequence.get(...) with next_by_code(...)",
                )
                return PatchPlan(
                    finding_id=finding.id,
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    source_digest=compute_source_digest(original_text),
                    edits=(edit,),
                    expected_postconditions=("ir_sequence_get_migrated",),
                    required_validators=("python_ast_parse", "rescan_clears_finding"),
                )

    return FixResult(
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        status=FixStatus.SKIPPED_STALE,
        reason=f"No ir.sequence.get(...) call found around line {finding.start_line}.",
        finding_id=finding.id,
    )


def generate_py_create_model_multi_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Migrate @api.model def create(self, vals) to @api.model_create_multi def create(self, vals_list)."""
    from odoo_migrator.scanners.python import _classify_model_create_method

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

    lines = original_text.splitlines(keepends=True)
    target_fn: ast.FunctionDef | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "create":
            min_line = min([node.lineno] + [getattr(d, "lineno", node.lineno) for d in node.decorator_list])
            if node.lineno == finding.start_line or min_line == finding.start_line:
                target_fn = node
                break

    if target_fn is None or target_fn.end_lineno is None or not target_fn.body:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No create() method found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    create_info = _classify_model_create_method(target_fn)
    if create_info is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason="create() method already uses @api.model_create_multi.",
            finding_id=finding.id,
        )

    pattern, param_name = create_info
    if pattern == "complex":
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="create() method has complex interleaved control flow requiring manual migration to @api.model_create_multi.",
            finding_id=finding.id,
        )

    first_lineno = min([target_fn.lineno] + [d.lineno for d in target_fn.decorator_list if d.lineno is not None])
    end_lineno = target_fn.end_lineno
    fn_start = _ast_pos_to_char_offset(lines, first_lineno, 0)
    fn_end = sum(len(l) for l in lines[:end_lineno])

    m_indent = re.match(r"^([ \t]*)", lines[target_fn.lineno - 1])
    method_indent = m_indent.group(1) if m_indent else "    "
    b_indent = re.match(r"^([ \t]*)", lines[target_fn.body[0].lineno - 1])
    body_indent = b_indent.group(1) if b_indent else method_indent + "    "
    step_indent = body_indent[len(method_indent):] if body_indent.startswith(method_indent) and len(body_indent) > len(method_indent) else "    "

    has_docstring = (
        isinstance(target_fn.body[0], ast.Expr)
        and isinstance(target_fn.body[0].value, ast.Constant)
        and isinstance(target_fn.body[0].value.value, str)
    )
    work_stmts = list(target_fn.body[1:]) if has_docstring else list(target_fn.body)
    if not work_stmts:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="create() method has no executable statements.",
            finding_id=finding.id,
        )

    prefix_lines = lines[target_fn.lineno : work_stmts[0].lineno - 1]
    header_block = f"{method_indent}@api.model_create_multi\n{method_indent}def create(self, vals_list):\n" + "".join(prefix_lines)

    def _rewrite_super_call_text(stmt_text: str) -> str:
        # Replace super(ClassName, self).create(param_name) -> super().create(vals_list)
        # or super(ClassName, custom_self).create(param_name) -> super(ClassName, custom_self).create(vals_list)
        rewritten = re.sub(
            rf"\bsuper\(\s*[A-Za-z_]\w*\s*,\s*self\s*\)\.create\(\s*{re.escape(param_name)}\s*\)",
            "super().create(vals_list)",
            stmt_text,
        )
        rewritten = re.sub(
            rf"\.create\(\s*{re.escape(param_name)}\s*\)",
            ".create(vals_list)",
            rewritten,
        )
        return rewritten

    if pattern == "decorator_only":
        body_text = "".join(lines[work_stmts[0].lineno - 1 : end_lineno])
        if (
            len(work_stmts) >= 2
            and isinstance(work_stmts[-2], ast.Assign)
            and len(work_stmts[-2].targets) == 1
            and isinstance(work_stmts[-2].targets[0], ast.Name)
            and isinstance(work_stmts[-1], ast.Return)
            and isinstance(work_stmts[-1].value, ast.Name)
            and work_stmts[-1].value.id == work_stmts[-2].targets[0].id
        ):
            pre_body = "".join(lines[work_stmts[0].lineno - 1 : work_stmts[-2].lineno - 1])
            body_text = pre_body + f"{body_indent}return super().create(vals_list)\n"
        else:
            body_text = _rewrite_super_call_text(body_text)
        replacement = header_block + body_text
    elif pattern == "pre_super_dict":
        if isinstance(work_stmts[-1], ast.Return) and isinstance(work_stmts[-1].value, ast.Call):
            pre_stmts = work_stmts[:-1]
        else:
            pre_stmts = work_stmts[:-2]
        loop_var = param_name if param_name != "vals_list" else "vals"
        pre_lines = list(lines[pre_stmts[0].lineno - 1 : pre_stmts[-1].end_lineno])
        if param_name == "vals_list":
            pre_lines = [re.sub(r"\bvals_list\b", "vals", l) for l in pre_lines]
        indented_pre = [f"{step_indent}{l}" if l.strip() else l for l in pre_lines]
        replacement = (
            header_block
            + f"{body_indent}for {loop_var} in vals_list:\n"
            + "".join(indented_pre)
            + f"{body_indent}return super().create(vals_list)\n"
        )
    elif pattern == "pre_super_dict_if_else":
        if_stmt = work_stmts[-1]
        assert isinstance(if_stmt, ast.If)
        loop_var = param_name if param_name != "vals_list" else "vals"
        before_else_lines = list(lines[work_stmts[0].lineno - 1 : if_stmt.body[-1].end_lineno])
        orelse = if_stmt.orelse
        orelse_pre = (
            orelse[:-1]
            if (isinstance(orelse[-1], ast.Return) and isinstance(orelse[-1].value, ast.Call))
            else orelse[:-2]
        )
        else_pre_lines: list[str] = []
        if orelse_pre:
            raw_else_lines = list(lines[orelse_pre[0].lineno - 1 : orelse_pre[-1].end_lineno])
            for l in raw_else_lines:
                if l.startswith(step_indent):
                    else_pre_lines.append(l[len(step_indent):])
                else:
                    else_pre_lines.append(l)
        combined_pre = before_else_lines + else_pre_lines
        if param_name == "vals_list":
            combined_pre = [re.sub(r"\bvals_list\b", "vals", l) for l in combined_pre]
        indented_pre = [f"{step_indent}{l}" if l.strip() else l for l in combined_pre]
        replacement = (
            header_block
            + f"{body_indent}for {loop_var} in vals_list:\n"
            + "".join(indented_pre)
            + f"{body_indent}return super().create(vals_list)\n"
        )
    elif pattern == "post_super_record":
        assign_stmt = work_stmts[0]
        assert isinstance(assign_stmt, ast.Assign) and isinstance(assign_stmt.targets[0], ast.Name)
        res_var = assign_stmt.targets[0].id
        records_var = "records" if res_var != "records" else "created_records"
        super_line = _rewrite_super_call_text("".join(lines[assign_stmt.lineno - 1 : assign_stmt.end_lineno]))
        super_line = re.sub(rf"^([ \t]*){re.escape(res_var)}\b", rf"\1{records_var}", super_line, count=1)
        post_stmts = work_stmts[1:-1]
        post_lines = list(lines[post_stmts[0].lineno - 1 : post_stmts[-1].end_lineno])
        indented_post = [f"{step_indent}{l}" if l.strip() else l for l in post_lines]
        replacement = (
            header_block
            + super_line
            + f"{body_indent}for {res_var} in {records_var}:\n"
            + "".join(indented_post)
            + f"{body_indent}return {records_var}\n"
        )
    else:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Unsupported create() pattern '{pattern}'.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=fn_start,
        end_byte=fn_end,
        replacement=replacement,
        description="Migrate @api.model create(self, vals) to @api.model_create_multi create(self, vals_list)",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("create_model_multi_migrated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )





