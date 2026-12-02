"""Domain-grouped safe Python migration rewriters."""

import ast
import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ...models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from ..common import ast_pos_to_char_offset as _ast_pos_to_char_offset
from .fields import _VALID_PY_IDENTIFIER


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


def generate_py_user_has_groups_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace <rec>.user_has_groups(...) with <rec>.env.user.has_group(...) or has_groups(...)."""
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
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "user_has_groups"
            and getattr(node, "lineno", None) == finding.start_line
        ):
            if isinstance(node.func.value, ast.Call) and isinstance(node.func.value.func, ast.Name) and node.func.value.func.id == "super":
                continue
            arg_node = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "groups"), None)
            if isinstance(arg_node, ast.Constant) and isinstance(arg_node.value, str) and "," not in arg_node.value and "!" not in arg_node.value:
                target_method = "has_group"
            else:
                target_method = "has_groups"

            val_s = _ast_pos_to_char_offset(lines, node.func.value.lineno, node.func.value.col_offset)
            val_e = _ast_pos_to_char_offset(lines, node.func.value.end_lineno, node.func.value.end_col_offset)
            raw_receiver = original_text[val_s:val_e]
            func_s = _ast_pos_to_char_offset(lines, node.func.lineno, node.func.col_offset)
            func_e = _ast_pos_to_char_offset(lines, node.func.end_lineno, node.func.end_col_offset)
            edits.append(
                SourceEdit(
                    start_byte=func_s,
                    end_byte=func_e,
                    replacement=f"{raw_receiver}.env.user.{target_method}",
                    description=f"Replace removed .user_has_groups() with .env.user.{target_method}()",
                )
            )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching .user_has_groups() call found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("user_has_groups_migrated_to_env_user",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_company_default_get_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace <env>['res.company']._company_default_get(...) with <env>.company."""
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
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_company_default_get"
            and getattr(node, "lineno", None) == finding.start_line
        ):
            recv = node.func.value
            while isinstance(recv, ast.Call) and isinstance(recv.func, ast.Attribute) and recv.func.attr in {"sudo", "with_context", "with_user"}:
                recv = recv.func.value
            if not (
                isinstance(recv, ast.Subscript)
                and isinstance(recv.slice, ast.Constant)
                and recv.slice.value == "res.company"
                and (
                    (isinstance(recv.value, ast.Attribute) and recv.value.attr == "env")
                    or (isinstance(recv.value, ast.Name) and recv.value.id == "env")
                )
            ):
                continue

            env_s = _ast_pos_to_char_offset(lines, recv.value.lineno, recv.value.col_offset)
            env_e = _ast_pos_to_char_offset(lines, recv.value.end_lineno, recv.value.end_col_offset)
            raw_env = original_text[env_s:env_e]
            call_s = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
            call_e = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
            edits.append(
                SourceEdit(
                    start_byte=call_s,
                    end_byte=call_e,
                    replacement=f"{raw_env}.company",
                    description="Replace removed res.company._company_default_get() with env.company",
                )
            )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching env['res.company']._company_default_get() call found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("company_default_get_migrated_to_env_company",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_model_flush_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace <env>[model].flush(...) with <env>[model].flush_model(...)."""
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
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "flush"
            and getattr(node, "lineno", None) == finding.start_line
        ):
            recv = node.func.value
            while isinstance(recv, ast.Call) and isinstance(recv.func, ast.Attribute) and recv.func.attr in {"sudo", "with_context", "with_user"}:
                recv = recv.func.value
            if not (
                isinstance(recv, ast.Subscript)
                and isinstance(recv.slice, ast.Constant)
                and isinstance(recv.slice.value, str)
                and (
                    (isinstance(recv.value, ast.Attribute) and recv.value.attr == "env")
                    or (isinstance(recv.value, ast.Name) and recv.value.id == "env")
                )
            ):
                continue

            func_s = _ast_pos_to_char_offset(lines, node.func.lineno, node.func.col_offset)
            func_e = _ast_pos_to_char_offset(lines, node.func.end_lineno, node.func.end_col_offset)
            raw_func = original_text[func_s:func_e]
            if raw_func.endswith(".flush"):
                edits.append(
                    SourceEdit(
                        start_byte=func_e - len("flush"),
                        end_byte=func_e,
                        replacement="flush_model",
                        description="Replace removed Model.flush() with Model.flush_model()",
                    )
                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching env[model].flush() call found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("model_flush_migrated_to_flush_model",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_env_context_assign_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Rewrite 'self.env.context = ...' in model classes to 'self = self.with_context(...)' or 'self = self.with_env(self.env(context=...))'."""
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

    target_ctx = finding.target_context or {}
    if (
        not target_ctx.get("in_model_class")
        or target_ctx.get("is_env_var")
        or target_ctx.get("base") != "self"
        or target_ctx.get("target_count", 1) != 1
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason="Only single-target 'self.env.context = ...' inside a model class is auto-fixed; use 'env(context=...)' or 'with_context(...)' manually.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and getattr(node, "lineno", None) == finding.start_line
            and len(node.targets) == 1
        ):
            tgt = node.targets[0]
            if not (
                isinstance(tgt, ast.Attribute)
                and tgt.attr == "context"
                and isinstance(tgt.value, ast.Attribute)
                and tgt.value.attr == "env"
                and isinstance(tgt.value.value, ast.Name)
                and tgt.value.value.id == "self"
            ):
                continue

            s = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
            e = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)

            val = node.value
            replacement: str | None = None
            if (
                isinstance(val, ast.Call)
                and isinstance(val.func, ast.Name)
                and val.func.id == "dict"
                and len(val.args) == 1
                and isinstance(val.args[0], ast.Attribute)
                and ast.unparse(val.args[0]) == "self.env.context"
                and val.keywords
            ):
                kw_start = _ast_pos_to_char_offset(lines, val.keywords[0].lineno, val.keywords[0].col_offset)
                kw_end = _ast_pos_to_char_offset(lines, val.keywords[-1].end_lineno, val.keywords[-1].end_col_offset)
                kw_src = original_text[kw_start:kw_end]
                replacement = f"self = self.with_context({kw_src})"
            else:
                val_s = _ast_pos_to_char_offset(lines, val.lineno, val.col_offset)
                val_e = _ast_pos_to_char_offset(lines, val.end_lineno, val.end_col_offset)
                val_src = original_text[val_s:val_e]
                replacement = f"self = self.with_env(self.env(context={val_src}))"

            edits.append(
                SourceEdit(
                    start_byte=s,
                    end_byte=e,
                    replacement=replacement,
                    description="Replace read-only 'self.env.context = ...' with 'self.with_context(...)' / 'self.with_env(...)'",
                )
            )
            break

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching 'self.env.context = ...' assignment found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("env_context_assignment_replaced",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_self_context_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace deprecated '._context' recordset attribute reads with '.env.context'."""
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
    target_ctx = finding.target_context or {}
    expected_base = target_ctx.get("base")
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Load)
            and node.attr == "_context"
            and getattr(node, "lineno", None) == finding.start_line
        ):
            if expected_base:
                try:
                    base_src = ast.unparse(node.value)
                except Exception:
                    base_src = ""
                if base_src != expected_base:
                    continue
            s = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
            e = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
            raw = original_text[s:e]
            if raw.endswith("._context") or raw.endswith("_context"):
                edits.append(
                    SourceEdit(
                        start_byte=e - len("_context"),
                        end_byte=e,
                        replacement="env.context",
                        description="Replace deprecated '._context' with '.env.context'",
                    )
                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching '._context' attribute access found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("self_context_replaced_with_env_context",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )
