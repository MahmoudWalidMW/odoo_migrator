"""Shared remap tables and domain helpers delegating to versioned migration knowledge."""

import re
from typing import Any

from .versioned_knowledge import (
    candidate_xpath_replacements,
    get_model_renames,
    get_module_remaps,
    get_related_renames,
    get_view_inherit_remaps,
    get_xml_ref_remaps,
    remap_field_path,
)

KNOWN_ODOO19_MODEL_RENAMES: dict[str, str] = get_model_renames(19)
KNOWN_ODOO19_RELATED_RENAMES: dict[str, str] = get_related_renames(19)
KNOWN_MODULE_REMAPS: dict[str, str] = get_module_remaps(19)
KNOWN_VIEW_INHERIT_REMAPS: dict[str, str] = get_view_inherit_remaps(19)
KNOWN_XML_REF_REMAPS: dict[str, str] = get_xml_ref_remaps(19)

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


__all__ = [
    "KNOWN_ODOO19_MODEL_RENAMES",
    "KNOWN_ODOO19_RELATED_RENAMES",
    "KNOWN_MODULE_REMAPS",
    "KNOWN_VIEW_INHERIT_REMAPS",
    "KNOWN_XML_REF_REMAPS",
    "KNOWN_COMODEL_MODULE_MAP",
    "VALID_IDENTIFIER",
    "ALLOWED_ATTR_KEYS",
    "convert_domain_to_expr",
    "candidate_xpath_replacements",
    "remap_field_path",
]
