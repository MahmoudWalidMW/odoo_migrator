"""Domain-grouped safe Python migration rewriters."""

import ast
import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.migration_knowledge.versioned_knowledge import (
    get_model_renames,
    get_related_renames,
    remap_field_path,
)
from odoo_migrator.rules.registry import RuleDefinition
from ...models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from ..common import ast_pos_to_char_offset as _ast_pos_to_char_offset


_VALID_PY_IDENTIFIER = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


KNOWN_ODOO19_MODEL_RENAMES: dict[str, str] = get_model_renames(19)
KNOWN_ODOO19_RELATED_RENAMES: dict[str, str] = get_related_renames(19)


def _safe_literal(node: ast.AST | None) -> Any:
    if node is None:
        return None
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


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


def generate_py_field_track_visibility_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Migrate legacy track_visibility='onchange'|'always' to tracking=True, or remove track_visibility='never'|False."""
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

    target_call: ast.Call | None = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.lineno == finding.start_line and isinstance(node.value, ast.Call):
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
    target_kw = next((kw for kw in target_call.keywords if kw.arg == "track_visibility"), None)
    if target_kw is None or target_kw.lineno is None or target_kw.col_offset is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No 'track_visibility=' keyword argument found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    val = _safe_literal(target_kw.value)
    lines = original_text.splitlines(keepends=True)
    kw_start = _ast_pos_to_char_offset(lines, target_kw.lineno, target_kw.col_offset)
    kw_end = _ast_pos_to_char_offset(lines, target_kw.value.end_lineno, target_kw.value.end_col_offset)

    if val in ("onchange", "always") or val is True:
        if "tracking" in kw_names:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Field call already specifies 'tracking=' alongside 'track_visibility='.",
                finding_id=finding.id,
            )
        edit = SourceEdit(
            start_byte=kw_start,
            end_byte=kw_end,
            replacement="tracking=True",
            description=f"Replace track_visibility={val!r} with tracking=True",
        )
        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=(edit,),
            expected_postconditions=("track_visibility_migrated_to_tracking",),
            required_validators=("python_ast_parse", "rescan_clears_finding"),
        )

    if val in ("never", False):
        import libcst as cst
        from libcst.metadata import MetadataWrapper, PositionProvider

        class _RemoveTrackVisibility(cst.CSTTransformer):
            METADATA_DEPENDENCIES = (PositionProvider,)

            def __init__(self, target_line: int) -> None:
                self.target_line = target_line
                self.removed = False

            def leave_Call(self, original_node: cst.Call, updated_node: cst.Call) -> cst.Call:
                pos = self.get_metadata(PositionProvider, original_node)
                if pos.start.line != self.target_line:
                    return updated_node
                kept = [
                    arg for arg in updated_node.args
                    if not (arg.keyword is not None and arg.keyword.value == "track_visibility")
                ]
                if len(kept) != len(updated_node.args):
                    self.removed = True
                    if kept and kept[-1].comma != cst.MaybeSentinel.DEFAULT and len(updated_node.args) == 1:
                        kept[-1] = kept[-1].with_changes(comma=cst.MaybeSentinel.DEFAULT)
                    return updated_node.with_changes(args=kept)
                return updated_node

        cst_mod = cst.parse_module(original_text)
        transformer = _RemoveTrackVisibility(finding.start_line)
        modified = MetadataWrapper(cst_mod).visit(transformer)
        if not transformer.removed:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Could not remove track_visibility argument cleanly.",
                finding_id=finding.id,
            )
        edit = SourceEdit(
            start_byte=0,
            end_byte=len(original_text),
            replacement=modified.code,
            description=f"Remove obsolete track_visibility={val!r} parameter",
        )
        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=(edit,),
            expected_postconditions=("track_visibility_removed",),
            required_validators=("python_ast_parse", "rescan_clears_finding"),
        )

    return FixResult(
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        status=FixStatus.SKIPPED_AMBIGUOUS,
        reason=f"Unrecognized track_visibility value {val!r}; requires manual review.",
        finding_id=finding.id,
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

    def _is_bool_lit_kw(kw: ast.keyword) -> bool:
        if kw.arg not in boolean_params or not isinstance(kw.value, ast.Constant):
            return False
        if isinstance(kw.value.value, str):
            return kw.value.value.strip() in ("True", "False", "1", "0")
        return type(kw.value.value) is int and kw.value.value in (0, 1)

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
                if _is_bool_lit_kw(kw):
                    target_kw = kw
                    break
        if target_kw is not None:
            break

    if target_kw is None:
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and getattr(node, "lineno", None) == finding.start_line:
                if _is_bool_lit_kw(node):
                    target_kw = node
                    break

    if target_kw is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No string/integer boolean keyword found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    val_node = target_kw.value
    raw_val = str(val_node.value).strip()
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
    target_version = int(context.get("target_version", 19))
    model_renames = get_model_renames(target_version)
    related_renames = get_related_renames(target_version)
    edits: list[SourceEdit] = []

    for sub in ast.walk(target_stmt):
        if (
            isinstance(sub, ast.Constant)
            and isinstance(sub.value, str)
            and sub.value in model_renames
            and sub.lineno is not None
            and sub.col_offset is not None
            and sub.end_lineno is not None
            and sub.end_col_offset is not None
        ):
            old_model = sub.value
            new_model = model_renames[old_model]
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
                    description=f"Remap model '{old_model}' to Odoo {target_version} '{new_model}'",
                )
            )
        elif (
            isinstance(sub, ast.Constant)
            and isinstance(sub.value, str)
            and sub.value in related_renames
            and sub.lineno is not None
            and sub.col_offset is not None
            and sub.end_lineno is not None
            and sub.end_col_offset is not None
        ):
            old_rel = sub.value
            new_rel = related_renames[old_rel]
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
            reason=f"Missing model has no known 1-to-1 Odoo {target_version} model rename; requires manual migration.",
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

    # Extract model_name from finding target_context or evidence if present
    model_name = (finding.target_context or {}).get("model")
    if not model_name:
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
    target_version = int(context.get("target_version", 19))

    for scope in scope_nodes:
        for node in ast.walk(scope):
            # 1. @api.depends(...) arguments
            if isinstance(node, ast.Call):
                func_name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
                if func_name in {"depends", "onchange", "constrains"}:
                    for arg in node.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            new_path, _ = remap_field_path(arg.value, model_name, target_version=target_version)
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
                        new_path, _ = remap_field_path(kw.value.value, model_name, target_version=target_version)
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


def generate_py_users_groups_id_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace proven res.users '.groups_id' attribute accesses and ormcache key expressions with '.group_ids'."""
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
    obs_kind = target_ctx.get("observation_kind")
    edits: list[SourceEdit] = []

    if obs_kind == "ORMCACHE_EXPR":
        expected_expr = target_ctx.get("expression")
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and getattr(node, "lineno", None) == finding.start_line
                and (expected_expr is None or node.value == expected_expr)
            ):
                s = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
                e = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
                raw = original_text[s:e]
                replaced = re.sub(
                    r"\b((?:[\w.]+\.)?env\.user|self)\.groups_id\b",
                    r"\1.group_ids",
                    raw,
                )
                if replaced != raw:
                    edits.append(
                        SourceEdit(
                            start_byte=s,
                            end_byte=e,
                            replacement=replaced,
                            description="Rename res.users '.groups_id' to '.group_ids' inside @ormcache key expression",
                        )
                    )
    else:
        expected_base = target_ctx.get("base")
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "groups_id"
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
                if raw.endswith(".groups_id") or raw.endswith("groups_id"):
                    edits.append(
                        SourceEdit(
                            start_byte=e - len("groups_id"),
                            end_byte=e,
                            replacement="group_ids",
                            description="Rename proven res.users '.groups_id' access to '.group_ids'",
                        )
                    )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching res.users '.groups_id' access found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("users_groups_id_migrated_to_group_ids",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_product_type_storable_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace proven product '.type == \"product\"' comparisons with '.is_storable'."""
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

    parent_map: dict[ast.AST, ast.AST] = {}
    for p in ast.walk(tree):
        for child in ast.iter_child_nodes(p):
            parent_map[child] = p

    lines = original_text.splitlines(keepends=True)
    target_ctx = finding.target_context or {}
    obs_kind = target_ctx.get("observation_kind")
    edits: list[SourceEdit] = []

    if obs_kind == "PRODUCT_TYPE_DOMAIN":
        for node in ast.walk(tree):
            if not (getattr(node, "lineno", None) == finding.start_line):
                continue
            if isinstance(node, ast.List):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Tuple) and len(sub.elts) == 3:
                        f_node, op_node, v_node = sub.elts
                        if (
                            isinstance(f_node, ast.Constant)
                            and f_node.value in {"type", "product_id.type", "product_tmpl_id.type"}
                            and isinstance(op_node, ast.Constant)
                            and op_node.value in {"=", "!="}
                            and isinstance(v_node, ast.Constant)
                            and v_node.value == "product"
                        ):
                            ts = _ast_pos_to_char_offset(lines, sub.lineno, sub.col_offset)
                            te = _ast_pos_to_char_offset(lines, sub.end_lineno, sub.end_col_offset)
                            new_field = "is_storable" if f_node.value == "type" else f_node.value[:-4] + "is_storable"
                            bool_val = "True" if op_node.value == "=" else "False"
                            edits.append(
                                SourceEdit(
                                    start_byte=ts,
                                    end_byte=te,
                                    replacement=f"('{new_field}', '=', {bool_val})",
                                    description="Replace ('type', ..., 'product') domain leaf with ('is_storable', '=', ...)",
                                )
                            )
                break
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and "product" in node.value and "type" in node.value:
                s = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
                e = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
                raw = original_text[s:e]
                replaced = re.sub(
                    r"\(\s*(['\"])((?:product_id\.|product_tmpl_id\.)?)type\1\s*,\s*(['\"])(=|!=)\3\s*,\s*(['\"])product\5\s*\)",
                    lambda m: f"({m.group(1)}{m.group(2)}is_storable{m.group(1)}, {m.group(3)}={m.group(3)}, {'True' if m.group(4) == '=' else 'False'})",
                    raw,
                )
                if replaced != raw:
                    edits.append(
                        SourceEdit(
                            start_byte=s,
                            end_byte=e,
                            replacement=replaced,
                            description="Replace ('type', ..., 'product') in string domain with ('is_storable', '=', ...)",
                        )
                    )
                break
    else:
        expected_base = target_ctx.get("base")
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Compare)
                and len(node.ops) == 1
                and len(node.comparators) == 1
                and isinstance(node.ops[0], (ast.Eq, ast.NotEq))
                and getattr(node, "lineno", None) == finding.start_line
            ):
                left, right = node.left, node.comparators[0]
                attr_node = None
                if isinstance(left, ast.Attribute) and left.attr == "type" and isinstance(right, ast.Constant) and right.value == "product":
                    attr_node = left
                elif isinstance(right, ast.Attribute) and right.attr == "type" and isinstance(left, ast.Constant) and left.value == "product":
                    attr_node = right
                if attr_node is None:
                    continue
                if expected_base:
                    try:
                        base_src = ast.unparse(attr_node.value)
                    except Exception:
                        base_src = ""
                    if base_src != expected_base:
                        continue

                val_s = _ast_pos_to_char_offset(lines, attr_node.value.lineno, attr_node.value.col_offset)
                val_e = _ast_pos_to_char_offset(lines, attr_node.value.end_lineno, attr_node.value.end_col_offset)
                raw_base = original_text[val_s:val_e]
                s = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
                e = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
                parent = parent_map.get(node)

                if isinstance(node.ops[0], ast.Eq):
                    edits.append(
                        SourceEdit(
                            start_byte=s,
                            end_byte=e,
                            replacement=f"{raw_base}.is_storable",
                            description="Replace 'product.type == \"product\"' with 'product.is_storable'",
                        )
                    )
                elif isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not):
                    ps = _ast_pos_to_char_offset(lines, parent.lineno, parent.col_offset)
                    pe = _ast_pos_to_char_offset(lines, parent.end_lineno, parent.end_col_offset)
                    edits.append(
                        SourceEdit(
                            start_byte=ps,
                            end_byte=pe,
                            replacement=f"{raw_base}.is_storable",
                            description="Replace 'not (product.type != \"product\")' with 'product.is_storable'",
                        )
                    )
                else:
                    needs_parens = isinstance(parent, (ast.Compare, ast.BinOp, ast.Attribute, ast.Subscript))
                    rep = f"(not {raw_base}.is_storable)" if needs_parens else f"not {raw_base}.is_storable"
                    edits.append(
                        SourceEdit(
                            start_byte=s,
                            end_byte=e,
                            replacement=rep,
                            description="Replace 'product.type != \"product\"' with 'not product.is_storable'",
                        )
                    )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching product '.type == \"product\"' comparison found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("product_type_migrated_to_is_storable",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_uom_category_compare_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace uom_a.category_id == uom_b.category_id with guarded _has_common_reference()."""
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
    expected_left = target_ctx.get("left_base")
    expected_right = target_ctx.get("right_base")
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and len(node.comparators) == 1
            and isinstance(node.ops[0], (ast.Eq, ast.NotEq))
            and isinstance(node.left, ast.Attribute)
            and node.left.attr == "category_id"
            and isinstance(node.comparators[0], ast.Attribute)
            and node.comparators[0].attr == "category_id"
            and getattr(node, "lineno", None) == finding.start_line
        ):
            left_node = node.left.value
            right_node = node.comparators[0].value
            try:
                if expected_left and ast.unparse(left_node) != expected_left:
                    continue
                if expected_right and ast.unparse(right_node) != expected_right:
                    continue
            except Exception:
                continue

            ls = _ast_pos_to_char_offset(lines, left_node.lineno, left_node.col_offset)
            le = _ast_pos_to_char_offset(lines, left_node.end_lineno, left_node.end_col_offset)
            rs = _ast_pos_to_char_offset(lines, right_node.lineno, right_node.col_offset)
            re_off = _ast_pos_to_char_offset(lines, right_node.end_lineno, right_node.end_col_offset)
            raw_left = original_text[ls:le]
            raw_right = original_text[rs:re_off]
            cs = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
            ce = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)

            if isinstance(node.ops[0], ast.Eq):
                rep = f"({raw_left} and {raw_right} and {raw_left}._has_common_reference({raw_right}))"
            else:
                rep = f"(not ({raw_left} and {raw_right} and {raw_left}._has_common_reference({raw_right})))"

            edits.append(
                SourceEdit(
                    start_byte=cs,
                    end_byte=ce,
                    replacement=rep,
                    description="Replace uom.category_id comparison with guarded _has_common_reference()",
                )
            )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching uom.category_id comparison found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("uom_category_compare_migrated_to_has_common_reference",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_partner_mobile_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace proven res.partner '.mobile' reads with '.phone'."""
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
            and node.attr == "mobile"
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
            if raw.endswith(".mobile") or raw.endswith("mobile"):
                edits.append(
                    SourceEdit(
                        start_byte=e - len("mobile"),
                        end_byte=e,
                        replacement="phone",
                        description="Rename proven res.partner '.mobile' access to '.phone'",
                    )
                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching res.partner '.mobile' attribute access found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("partner_mobile_renamed_to_phone",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )
