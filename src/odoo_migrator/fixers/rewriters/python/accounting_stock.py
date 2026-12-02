"""Domain-grouped safe Python migration rewriters."""

import ast
import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ...models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from ..common import ast_pos_to_char_offset as _ast_pos_to_char_offset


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


_STOCK_QTY_ATTR_MAP: dict[str, str] = {
    "qty_done": "quantity",
    "reserved_uom_qty": "quantity_product_uom",
    "quantity_done": "quantity",
}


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
            description="Forward package_id/package_dest_id arguments to super()",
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


def generate_py_payment_ref_memo_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace proven account.payment '.ref' attribute reads with '.memo'."""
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
    expected_base = (finding.target_context or {}).get("base")
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Load)
            and node.attr == "ref"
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
            if raw.endswith(".ref") or raw.endswith("ref"):
                edits.append(
                    SourceEdit(
                        start_byte=e - 3,
                        end_byte=e,
                        replacement="memo",
                        description="Rename proven account.payment '.ref' access to '.memo'",
                    )
                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching account.payment '.ref' attribute access found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("payment_ref_migrated_to_memo",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_account_deprecated_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace proven account.account '.deprecated' attribute reads with inverted '.active'."""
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
    expected_base = (finding.target_context or {}).get("base")
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Load)
            and node.attr == "deprecated"
            and getattr(node, "lineno", None) == finding.start_line
        ):
            if expected_base:
                try:
                    base_src = ast.unparse(node.value)
                except Exception:
                    base_src = ""
                if base_src != expected_base:
                    continue
            val_s = _ast_pos_to_char_offset(lines, node.value.lineno, node.value.col_offset)
            val_e = _ast_pos_to_char_offset(lines, node.value.end_lineno, node.value.end_col_offset)
            raw_base = original_text[val_s:val_e]
            s = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
            e = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)

            parent = parent_map.get(node)
            if isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not):
                ps = _ast_pos_to_char_offset(lines, parent.lineno, parent.col_offset)
                pe = _ast_pos_to_char_offset(lines, parent.end_lineno, parent.end_col_offset)
                edits.append(
                    SourceEdit(
                        start_byte=ps,
                        end_byte=pe,
                        replacement=f"{raw_base}.active",
                        description="Replace 'not account.deprecated' with 'account.active'",
                    )
                )
            else:
                needs_parens = isinstance(parent, (ast.Compare, ast.BinOp, ast.Attribute, ast.Subscript))
                rep = f"(not {raw_base}.active)" if needs_parens else f"not {raw_base}.active"
                edits.append(
                    SourceEdit(
                        start_byte=s,
                        end_byte=e,
                        replacement=rep,
                        description="Replace 'account.deprecated' with 'not account.active'",
                    )
                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching account.account '.deprecated' attribute access found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("account_deprecated_migrated_to_active",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_picking_move_ids_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace proven stock.picking '.move_ids_without_package' / '.move_lines' reads with '.move_ids'."""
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
    expected_old = target_ctx.get("old_field")
    target_version = int(context.get("target_version", 19))
    default_legacy = {"move_ids_without_package", "move_lines"} if target_version >= 19 else {"move_lines"}
    legacy_attrs = {expected_old} if expected_old else default_legacy
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Load)
            and node.attr in legacy_attrs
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
            if raw.endswith(f".{node.attr}") or raw.endswith(node.attr):
                edits.append(
                    SourceEdit(
                        start_byte=e - len(node.attr),
                        end_byte=e,
                        replacement="move_ids",
                        description=f"Rename proven stock.picking '.{node.attr}' access to '.move_ids'",
                    )
                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching stock.picking legacy move_ids attribute access found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("picking_move_ids_unified",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_invoice_widget_json_loads_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Guard json.loads(x) on account.move payment widget values that may already be dict/False."""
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
    expected_arg = (finding.target_context or {}).get("arg_name")
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "json"
            and node.func.attr == "loads"
            and len(node.args) == 1
            and not node.keywords
            and getattr(node, "lineno", None) == finding.start_line
        ):
            arg0 = node.args[0]
            arg_s = _ast_pos_to_char_offset(lines, arg0.lineno, arg0.col_offset)
            arg_e = _ast_pos_to_char_offset(lines, arg0.end_lineno, arg0.end_col_offset)
            raw_arg = original_text[arg_s:arg_e]
            if expected_arg and raw_arg != expected_arg:
                continue
            cs = _ast_pos_to_char_offset(lines, node.lineno, node.col_offset)
            ce = _ast_pos_to_char_offset(lines, node.end_lineno, node.end_col_offset)
            edits.append(
                SourceEdit(
                    start_byte=cs,
                    end_byte=ce,
                    replacement=f"(json.loads({raw_arg}) if isinstance({raw_arg}, (str, bytes, bytearray)) else {raw_arg})",
                    description="Guard json.loads() on account.move payment widget (dict/False in Odoo 16+)",
                )
            )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching json.loads() call found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("invoice_widget_json_loads_guarded",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_payment_action_cancel_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace proven account.payment '.cancel()' calls with '.action_cancel()'."""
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
            and node.func.attr == "cancel"
            and getattr(node, "lineno", None) == finding.start_line
        ):
            if isinstance(node.func.value, ast.Call) and isinstance(node.func.value.func, ast.Name) and node.func.value.func.id == "super":
                continue
            fs = _ast_pos_to_char_offset(lines, node.func.lineno, node.func.col_offset)
            fe = _ast_pos_to_char_offset(lines, node.func.end_lineno, node.func.end_col_offset)
            raw_func = original_text[fs:fe]
            if raw_func.endswith(".cancel"):
                edits.append(
                    SourceEdit(
                        start_byte=fe - len("cancel"),
                        end_byte=fe,
                        replacement="action_cancel",
                        description="Rename proven account.payment.cancel() to action_cancel()",
                    )
                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching account.payment.cancel() call found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("payment_cancel_renamed_to_action_cancel",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_sale_line_tax_id_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace proven sale.order.line '.tax_id' reads with '.tax_ids'."""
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
            and node.attr == "tax_id"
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
            if raw.endswith(".tax_id") or raw.endswith("tax_id"):
                edits.append(
                    SourceEdit(
                        start_byte=e - len("tax_id"),
                        end_byte=e,
                        replacement="tax_ids",
                        description="Rename proven sale.order.line '.tax_id' access to '.tax_ids'",
                    )
                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching sale.order.line '.tax_id' attribute access found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("sale_line_tax_id_renamed_to_tax_ids",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_move_date_invoice_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace proven account.move '.date_invoice' reads with '.invoice_date'."""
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
            and node.attr == "date_invoice"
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
            if raw.endswith(".date_invoice") or raw.endswith("date_invoice"):
                edits.append(
                    SourceEdit(
                        start_byte=e - len("date_invoice"),
                        end_byte=e,
                        replacement="invoice_date",
                        description="Rename proven account.move '.date_invoice' access to '.invoice_date'",
                    )
                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching account.move '.date_invoice' attribute access found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("move_date_invoice_renamed_to_invoice_date",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_account_company_ids_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace 'company_id' with 'company_ids' inside Python relational field domain=... kwargs."""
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
    expected_field = str(target_ctx.get("field_name") or "")
    paths = tuple(target_ctx.get("paths") or ("company_id",))
    paths_set = set(paths)
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)):
            continue
        start_line = getattr(node, "lineno", 0)
        end_line = getattr(node, "end_lineno", start_line) or start_line
        if not (start_line <= finding.start_line <= end_line):
            continue
        if expected_field and not any(isinstance(t, ast.Name) and t.id == expected_field for t in node.targets):
            continue

        for kw in node.value.keywords:
            if kw.arg != "domain":
                continue
            val = kw.value
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                s = _ast_pos_to_char_offset(lines, val.lineno, val.col_offset)
                e = _ast_pos_to_char_offset(lines, val.end_lineno, val.end_col_offset)
                raw = original_text[s:e]
                new_raw = raw
                for p in paths:
                    if p == "company_id":
                        new_raw = re.sub(
                            r"(\(\s*(['\"]))company_id(\2\s*,)",
                            r"\1company_ids\3",
                            new_raw,
                        )
                    elif p.endswith(".company_id"):
                        prefix = re.escape(p[: -len(".company_id")])
                        new_raw = re.sub(
                            rf"(\(\s*(['\"]){prefix}\.)company_id(\2\s*,)",
                            r"\1company_ids\3",
                            new_raw,
                        )
                if new_raw != raw:
                    edits.append(
                        SourceEdit(
                            start_byte=s,
                            end_byte=e,
                            replacement=new_raw,
                            description=f"Migrate field '{expected_field}' domain 'company_id' to 'company_ids'",
                        )
                    )
            elif isinstance(val, (ast.List, ast.Tuple)):
                for sub in ast.walk(val):
                    if isinstance(sub, (ast.Tuple, ast.List)) and len(sub.elts) == 3:
                        f_node = sub.elts[0]
                        if (
                            isinstance(f_node, ast.Constant)
                            and isinstance(f_node.value, str)
                            and f_node.value in paths_set
                        ):
                            fs = _ast_pos_to_char_offset(lines, f_node.lineno, f_node.col_offset)
                            fe = _ast_pos_to_char_offset(lines, f_node.end_lineno, f_node.end_col_offset)
                            old_tok = original_text[fs:fe]
                            idx = old_tok.rfind("company_id")
                            if idx != -1:
                                new_tok = old_tok[:idx] + "company_ids" + old_tok[idx + len("company_id") :]
                                edits.append(
                                    SourceEdit(
                                        start_byte=fs,
                                        end_byte=fe,
                                        replacement=new_tok,
                                        description=f"Migrate field '{expected_field}' domain 'company_id' to 'company_ids'",
                                    )
                                )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching account.account company_id field domain found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("py_account_company_ids_migrated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_account_deprecated_domain_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace ('deprecated', '=', False/True) with ('active', '=', True/False) inside Python field domain."""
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
    expected_field = str(target_ctx.get("field_name") or "")
    paths = tuple(target_ctx.get("paths") or ("deprecated",))
    paths_set = set(paths)
    edits: list[SourceEdit] = []

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)):
            continue
        start_line = getattr(node, "lineno", 0)
        end_line = getattr(node, "end_lineno", start_line) or start_line
        if not (start_line <= finding.start_line <= end_line):
            continue
        if expected_field and not any(isinstance(t, ast.Name) and t.id == expected_field for t in node.targets):
            continue

        for kw in node.value.keywords:
            if kw.arg != "domain":
                continue
            val = kw.value
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                s = _ast_pos_to_char_offset(lines, val.lineno, val.col_offset)
                e = _ast_pos_to_char_offset(lines, val.end_lineno, val.end_col_offset)
                raw = original_text[s:e]
                new_raw = raw
                for p in paths:
                    prefix = re.escape(p[: -len(".deprecated")] + ".") if p.endswith(".deprecated") else ""
                    active_field = f"{p[: -len('.deprecated')]}.active" if p.endswith(".deprecated") else "active"
                    pat = re.compile(rf"\(\s*(['\"]){prefix}deprecated\1\s*,\s*(['\"])(=|!=)\2\s*,\s*(True|False)\s*\)")

                    def _repl(m: re.Match[str], af: str = active_field) -> str:
                        q1, op_q, op, val_str = m.group(1), m.group(2), m.group(3), m.group(4)
                        new_bool = (val_str != "True") if op == "=" else (val_str == "True")
                        return f"({q1}{af}{q1}, {op_q}={op_q}, {new_bool})"

                    new_raw = pat.sub(_repl, new_raw)
                if new_raw != raw:
                    edits.append(
                        SourceEdit(
                            start_byte=s,
                            end_byte=e,
                            replacement=new_raw,
                            description=f"Migrate field '{expected_field}' domain 'deprecated' to inverted 'active'",
                        )
                    )
            elif isinstance(val, (ast.List, ast.Tuple)):
                for sub in ast.walk(val):
                    if isinstance(sub, (ast.Tuple, ast.List)) and len(sub.elts) == 3:
                        f_node, op_node, v_node = sub.elts
                        if (
                            isinstance(f_node, ast.Constant)
                            and isinstance(f_node.value, str)
                            and f_node.value in paths_set
                            and isinstance(op_node, ast.Constant)
                            and op_node.value in {"=", "!="}
                            and isinstance(v_node, ast.Constant)
                            and isinstance(v_node.value, bool)
                        ):
                            ts = _ast_pos_to_char_offset(lines, sub.lineno, sub.col_offset)
                            te = _ast_pos_to_char_offset(lines, sub.end_lineno, sub.end_col_offset)
                            old_tup = original_text[ts:te]
                            new_bool = (not v_node.value) if op_node.value == "=" else v_node.value
                            active_name = f"{f_node.value[:-len('.deprecated')]}.active" if f_node.value.endswith(".deprecated") else "active"
                            q_match = re.search(r"(['\"])", old_tup)
                            q = q_match.group(1) if q_match else "'"
                            new_tup = f"({q}{active_name}{q}, {q}={q}, {new_bool})"
                            if isinstance(sub, ast.List):
                                new_tup = f"[{q}{active_name}{q}, {q}={q}, {new_bool}]"
                            edits.append(
                                SourceEdit(
                                    start_byte=ts,
                                    end_byte=te,
                                    replacement=new_tup,
                                    description=f"Migrate field '{expected_field}' domain 'deprecated' to inverted 'active'",
                                )
                            )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching account.account deprecated boolean domain found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("py_account_deprecated_domain_migrated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_fields_date_datetime_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Safely rewrite fields.date -> fields.Date and fields.datetime -> fields.Datetime on target line."""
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
    line_starts: list[int] = [0]
    for ln in lines:
        line_starts.append(line_starts[-1] + len(ln))

    edits: list[SourceEdit] = []
    seen_spans: set[tuple[int, int]] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "fields"
            and node.attr in ("date", "datetime")
            and getattr(node, "lineno", None) == finding.start_line
            and getattr(node, "end_lineno", None) is not None
            and getattr(node, "end_col_offset", None) is not None
        ):
            attr_end = line_starts[node.end_lineno - 1] + node.end_col_offset
            attr_start = attr_end - len(node.attr)
            if original_text[attr_start:attr_end] != node.attr or (attr_start, attr_end) in seen_spans:
                continue
            seen_spans.add((attr_start, attr_end))
            rep = "Date" if node.attr == "date" else "Datetime"
            edits.append(
                SourceEdit(
                    start_byte=attr_start,
                    end_byte=attr_end,
                    replacement=rep,
                    description=f"Replace fields.{node.attr} with fields.{rep}",
                )
            )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching fields.date or fields.datetime access found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("py_fields_date_datetime_migrated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )


def generate_py_tools_misc_xlsxwriter_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Rewrite 'from odoo.tools.misc import xlsxwriter' to 'import xlsxwriter'."""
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
    line_starts: list[int] = [0]
    for ln in lines:
        line_starts.append(line_starts[-1] + len(ln))

    edits: list[SourceEdit] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module in ("odoo.tools.misc", "odoo.tools")
            and getattr(node, "lineno", None) == finding.start_line
            and getattr(node, "end_lineno", None) is not None
            and getattr(node, "end_col_offset", None) is not None
        ):
            xlsx_aliases = [a for a in node.names if a.name == "xlsxwriter"]
            if not xlsx_aliases:
                continue
            as_suffix = f" as {xlsx_aliases[0].asname}" if xlsx_aliases[0].asname else ""
            stmt_start = line_starts[node.lineno - 1] + node.col_offset
            stmt_end = line_starts[node.end_lineno - 1] + node.end_col_offset
            indent = original_text[line_starts[node.lineno - 1]:stmt_start]
            if len(node.names) == 1:
                replacement = f"import xlsxwriter{as_suffix}"
            else:
                remaining = ", ".join(
                    f"{a.name} as {a.asname}" if a.asname else a.name
                    for a in node.names
                    if a.name != "xlsxwriter"
                )
                replacement = f"from {node.module} import {remaining}\n{indent}import xlsxwriter{as_suffix}"
            edits.append(
                SourceEdit(
                    start_byte=stmt_start,
                    end_byte=stmt_end,
                    replacement=replacement,
                    description="Replace 'from odoo.tools.misc import xlsxwriter' with 'import xlsxwriter'",
                )
            )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching odoo.tools.misc.xlsxwriter import found on target line.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("py_tools_misc_xlsxwriter_migrated",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )
