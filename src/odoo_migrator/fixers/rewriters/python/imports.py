"""Domain-grouped safe Python migration rewriters."""

import ast
import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ...models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from ..common import ast_pos_to_char_offset as _ast_pos_to_char_offset


_DOMAIN_ATTR_MAP: dict[str, str] = {
    "AND": "Domain.AND",
    "OR": "Domain.OR",
    "TRUE_DOMAIN": "Domain.TRUE",
    "FALSE_DOMAIN": "Domain.FALSE",
}


MOVED_TOOLS_SYMBOLS: frozenset[str] = frozenset({
    "email_re",
    "email_escape_char",
    "email_split_tuples",
    "email_addr_escapes_re",
    "mail_header_msgid_re",
})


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
