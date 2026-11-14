"""Pure Odoo 16 -> 19 remap tables and helpers shared across rules and fixers."""

import re
from typing import Any

KNOWN_ODOO19_MODEL_RENAMES: dict[str, str] = {
    "stock.quant.package": "stock.package",
    "procurement.group": "stock.reference",
    "account.analytic.group": "account.analytic.plan",
    "hr.contract": "hr.version",
}

KNOWN_ODOO19_RELATED_RENAMES: dict[str, str] = {
    "employee_id.contract_id": "employee_id.version_id",
}

KNOWN_MODULE_REMAPS: dict[str, str] = {
    "hr_contract": "hr",
    "hr_work_entry_contract": "hr_work_entry",
    "hr_work_entry_contract_enterprise": "hr_work_entry_enterprise",
}

KNOWN_VIEW_INHERIT_REMAPS: dict[str, str] = {
    "account_asset.view_account_asset_expense_form": "account_asset.view_account_asset_form",
    "hr.res_users_view_form_profile": "hr.res_users_view_form_preferences",
    "hr_contract.hr_contract_view_form": "hr.hr_contract_template_form_view",
    "l10n_gcc_invoice.arabic_english_invoice": "l10n_gcc_invoice.l10n_gcc_report_invoice_document",
}

KNOWN_XML_REF_REMAPS: dict[str, str] = {
    "hr_contract.model_hr_contract": "hr.model_hr_version",
    "hr_contract.structure_type_employee": "hr.structure_type_employee",
    "hr_contract.group_hr_contract_manager": "hr.group_hr_manager",
    "hr_contract.group_hr_contract_employee": "hr.group_hr_user",
    "hr_work_entry_contract.work_entry_type_leave": "hr_work_entry.work_entry_type_leave",
    "hr_work_entry_contract.work_entry_type_compensatory": "hr_work_entry.work_entry_type_compensatory",
    "hr_work_entry_contract.work_entry_type_home_working": "hr_work_entry.work_entry_type_home_working",
    "hr_work_entry_contract.work_entry_type_unpaid_leave": "hr_work_entry.work_entry_type_unpaid_leave",
    "hr_work_entry_contract.work_entry_type_sick_leave": "hr_work_entry.work_entry_type_sick_leave",
    "hr_work_entry_contract.work_entry_type_legal_leave": "hr_work_entry.work_entry_type_legal_leave",
    "hr_work_entry_contract_enterprise.menu_hr_payroll_root": "hr_work_entry_enterprise.menu_hr_payroll_root",
}

KNOWN_COMODEL_MODULE_MAP: dict[str, str] = {
    "account.tax": "account",
    "ir.attachment": "base",
    "res.company": "base",
    "res.partner": "base",
    "res.users": "base",
    "res.currency": "base",
    "product.category": "product",
    "product.attribute": "product",
    "stock.picking.type": "stock",
    "stock.picking": "stock",
    "stock.move": "stock",
    "stock.location": "stock",
    "stock.lot": "stock",
    "stock.quant": "stock",
    "stock.warehouse.orderpoint": "stock",
    "stock.reference": "mrp",
    "purchase.order": "purchase",
    "purchase.order.line": "purchase",
    "sale.order": "sale",
    "sale.order.line": "sale",
    "project.project": "project",
    "hr.payslip": "hr_payroll",
    "uom.uom": "uom",
    "product.product": "product",
    "product.template": "product",
    "pos.config": "point_of_sale",
    "pos.order": "point_of_sale",
    "pos.session": "point_of_sale",
    "pos.payment": "point_of_sale",
}

VALID_IDENTIFIER = re.compile(r"^(?:parent\.)?[a-zA-Z_][a-zA-Z0-9_]*$")
ALLOWED_ATTR_KEYS = ("invisible", "readonly", "required", "column_invisible")


def _format_rhs_literal(rhs: Any) -> str | None:
    if isinstance(rhs, bool):
        return "True" if rhs else "False"
    if rhs is None:
        return "False"
    if isinstance(rhs, (int, float)):
        return repr(rhs)
    if isinstance(rhs, str):
        if '"' in rhs or "'" in rhs or "&" in rhs or "<" in rhs or ">" in rhs:
            return None
        return f"'{rhs}'"
    if isinstance(rhs, (list, tuple)):
        formatted_items = []
        for item in rhs:
            f_item = _format_rhs_literal(item)
            if f_item is None:
                return None
            formatted_items.append(f_item)
        if len(formatted_items) == 1:
            return f"({formatted_items[0]},)"
        return f"({', '.join(formatted_items)})"
    return None


def _convert_single_leaf(leaf: Any) -> str | None:
    if not isinstance(leaf, (tuple, list)) or len(leaf) != 3:
        return None
    field_name, op, rhs = leaf
    if not isinstance(field_name, str) or not VALID_IDENTIFIER.match(field_name):
        return None
    if not isinstance(op, str):
        return None
    norm_op = op.strip()
    if norm_op == "=":
        norm_op = "=="
    elif norm_op == "<>":
        norm_op = "!="
    if norm_op not in ("==", "!=", "<", "<=", ">", ">=", "in", "not in"):
        return None

    if norm_op in ("in", "not in") and isinstance(rhs, str):
        rhs = (rhs,)
    rhs_str = _format_rhs_literal(rhs)
    if rhs_str is None:
        return None
    if norm_op in ("in", "not in") and not isinstance(rhs, (list, tuple)):
        return None

    xml_op = "&lt;" if norm_op == "<" else "&lt;=" if norm_op == "<=" else norm_op
    return f"{field_name} {xml_op} {rhs_str}"


def _parse_prefix_domain(tokens: list[Any], idx: int) -> tuple[str, str, int] | None:
    """Parse one prefix domain sub-expression starting at idx; returns (expr, top_op, next_idx)."""
    if idx >= len(tokens):
        return None
    tok = tokens[idx]
    if isinstance(tok, str):
        if tok == "!":
            sub = _parse_prefix_domain(tokens, idx + 1)
            if sub is None:
                return None
            sub_expr, _sub_op, next_idx = sub
            return f"not ({sub_expr})", "not", next_idx
        if tok in ("&", "|"):
            left = _parse_prefix_domain(tokens, idx + 1)
            if left is None:
                return None
            left_expr, left_op, idx2 = left
            right = _parse_prefix_domain(tokens, idx2)
            if right is None:
                return None
            right_expr, right_op, idx3 = right
            join_word = "or" if tok == "|" else "and"
            if left_op in ("and", "or") and left_op != join_word:
                left_expr = f"({left_expr})"
            if right_op in ("and", "or") and right_op != join_word:
                right_expr = f"({right_expr})"
            return f"{left_expr} {join_word} {right_expr}", join_word, idx3
        return None

    leaf_str = _convert_single_leaf(tok)
    if leaf_str is None:
        return None
    return leaf_str, "leaf", idx + 1


def convert_domain_to_expr(val: Any) -> str | None:
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, int) and val in (0, 1):
        return "True" if val == 1 else "False"
    if not isinstance(val, list):
        return None
    if len(val) == 0:
        return "False"

    parts: list[tuple[str, str]] = []
    idx = 0
    while idx < len(val):
        parsed = _parse_prefix_domain(val, idx)
        if parsed is None:
            return None
        expr_str, top_op, idx = parsed
        parts.append((expr_str, top_op))

    if len(parts) == 1:
        return parts[0][0]

    formatted_parts = [
        f"({expr_str})" if top_op == "or" else expr_str
        for expr_str, top_op in parts
    ]
    return " and ".join(formatted_parts)


def candidate_xpath_replacements(expr: str, parent_xmlid: str) -> list[tuple[str, str]]:
    """Generate ordered candidate XPath expressions and human-readable reasons."""
    candidates: list[tuple[str, str]] = []

    expr_list = re.sub(r"(^|/)tree(?=$|/|\[)", r"\1list", expr)
    if expr_list != expr:
        candidates.append((expr_list, "Rename <tree> step to <list> in XPath expression"))

    if "move_ids_without_package" in expr:
        expr_moves = expr_list.replace(
            "@name='move_ids_without_package'",
            "@name='move_ids'",
        ).replace(
            '@name="move_ids_without_package"',
            '@name="move_ids"',
        )
        if expr_moves != expr and expr_moves != expr_list:
            candidates.append((
                expr_moves,
                "Remap field move_ids_without_package to move_ids and <tree> to <list>",
            ))

    if parent_xmlid == "base.res_config_settings_view_form" and expr.strip() in (
        "//div[hasclass('settings')]",
        '//div[hasclass("settings")]',
    ):
        candidates.append((
            "//form",
            "Remap legacy res.config.settings //div[hasclass('settings')] container to //form",
        ))

    if parent_xmlid == "hr.hr_contract_template_form_view" and expr in (
        "//group[@name='salary']",
        '//group[@name="salary"]',
    ):
        candidates.append((
            "//group[@name='salary_info']",
            "Remap renamed contract salary group 'salary' to 'salary_info'",
        ))

    if "." in parent_xmlid:
        parent_mod = parent_xmlid.split(".")[0]
        prefix_token = f"%({parent_mod}."
        if prefix_token in expr:
            unprefixed = expr.replace(prefix_token, "%(")
            candidates.append((
                unprefixed,
                f"Normalize same-module action button reference in {parent_xmlid}",
            ))

    _view_field_renames = (
        ("ref", "memo", ("account.", "account_")),
        ("group_id", "plan_id", ("analytic.", "analytic_")),
        ("qty_done", "quantity", ("stock.", "stock_")),
        ("quantity_done", "quantity", ""),
        ("product_uom", "product_uom_id", ("purchase.", "purchase_")),
        ("taxes_id", "tax_ids", ("purchase.", "purchase_")),
        ("contract_id", "version_id", ("hr_payroll.", "hr_payroll_")),
    )
    for old_fname, new_fname, view_prefix in _view_field_renames:
        if parent_xmlid.startswith(view_prefix) and (
            f"@name='{old_fname}'" in expr or f'@name="{old_fname}"' in expr
        ):
            remapped_f = expr_list.replace(
                f"@name='{old_fname}'", f"@name='{new_fname}'"
            ).replace(
                f'@name="{old_fname}"', f'@name="{new_fname}"'
            )
            if remapped_f != expr:
                candidates.append((
                    remapped_f,
                    f"Remap renamed view field '{old_fname}' to '{new_fname}' in {parent_xmlid}",
                ))

    if "/field[@name=" in expr_list and not expr_list.startswith("//field[@name="):
        relaxed_desc = re.sub(r"(?<!/)/field(\[@name=)", r"//field\1", expr_list)
        if relaxed_desc != expr_list:
            candidates.append((
                relaxed_desc,
                f"Relax direct child field selector to descendant selector {relaxed_desc}",
            ))

    field_tail_match = re.match(r"^(?:/.+)/(field\[@name=(?:'[^']+'|\"[^\"]+\")\])$", expr)
    if field_tail_match and "/tree" not in expr and "/list" not in expr and "/form" not in expr:
        if "sheet" in expr:
            sheet_field_expr = f"//sheet//{field_tail_match.group(1)}"
            if sheet_field_expr != expr:
                candidates.append((
                    sheet_field_expr,
                    f"Simplify brittle container path to sheet-scoped field selector {sheet_field_expr}",
                ))
        short_field_expr = f"//{field_tail_match.group(1)}"
        if short_field_expr != expr:
            candidates.append((
                short_field_expr,
                f"Simplify brittle container path to direct field selector {short_field_expr}",
            ))

    return candidates


def remap_field_path(path: str, model_name: str | None = None) -> tuple[str, str | None]:
    """Remap known renamed field paths between Odoo versions."""
    parts = path.split(".")
    changed = False
    reasons = []

    new_parts = list(parts)
    for i, part in enumerate(parts):
        is_root = (i == 0)
        prev_part = parts[i - 1] if i > 0 else None

        if part == "qty_done":
            is_sml = (model_name in ("stock.move.line", None)) if is_root else True
            if is_sml:
                new_parts[i] = "quantity"
                changed = True
                reasons.append("Renamed 'qty_done' to 'quantity' on stock.move.line")

        elif part == "reserved_uom_qty":
            is_sml = (model_name in ("stock.move.line", None)) if is_root else True
            if is_sml:
                new_parts[i] = "quantity_product_uom"
                changed = True
                reasons.append("Renamed 'reserved_uom_qty' to 'quantity_product_uom' on stock.move.line")

        elif part == "quantity_done":
            is_move = (model_name in ("stock.move", "stock.move.line", None)) if is_root else True
            if is_move:
                new_parts[i] = "quantity"
                changed = True
                reasons.append("Renamed 'quantity_done' to 'quantity' on stock.move")

        elif part == "invoice_line_tax_ids":
            is_aml = (model_name in ("account.move.line", None)) if is_root else True
            if is_aml:
                new_parts[i] = "tax_ids"
                changed = True
                reasons.append("Renamed 'invoice_line_tax_ids' to 'tax_ids' on account.move.line")

        elif part == "date_invoice":
            is_am = (model_name in ("account.move", None)) if is_root else True
            if is_am:
                new_parts[i] = "invoice_date"
                changed = True
                reasons.append("Renamed 'date_invoice' to 'invoice_date' on account.move")

        elif part == "payment_date":
            is_payment = (model_name in ("account.payment", None)) if is_root else True
            if is_payment:
                new_parts[i] = "date"
                changed = True
                reasons.append("Renamed 'payment_date' to 'date' on account.payment")

        elif part == "contract_id":
            is_payslip = (model_name == "hr.payslip") if is_root else (
                prev_part in ("slip_id", "payslip_id", "payslip_ids")
                or (prev_part is not None and prev_part.endswith(("payslip_id", "payslip_ids", "slip_id", "slip_ids")))
            )
            if is_payslip:
                new_parts[i] = "version_id"
                changed = True
                reasons.append("Renamed 'contract_id' to 'version_id' on hr.payslip")

        elif part == "product_uom":
            is_po_so_line = (
                model_name in ("purchase.order.line", "sale.order.line", "stock.move", "stock.move.line", "account.move.line", None)
                or (model_name is not None and model_name.endswith(".line"))
            ) if is_root else True
            if is_po_so_line:
                new_parts[i] = "product_uom_id"
                changed = True
                reasons.append("Renamed 'product_uom' to 'product_uom_id' on order line")

    if changed:
        return (".".join(new_parts), "; ".join(reasons))
    return (path, None)
