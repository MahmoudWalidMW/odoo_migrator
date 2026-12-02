"""Shared constants and helper functions for migration rule evaluators."""

from typing import Any
import ast
import re
from lxml import etree
from odoo_migrator.domain.enums import Confidence, EvidenceType, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.evidence import Evidence
from odoo_migrator.rules.evaluation import (
    EvaluationState,
    EvidenceResolution,
    EvidenceState,
    RuleEvaluationResult,
    get_default_evaluator_registry,
    resolve_direct_parent_view_available,
    resolve_target_model_absent_certain,
    resolve_target_xmlid_absent_certain,
)
from odoo_migrator.rules.registry import EvidenceRequirement, RuleDefinition, RuleLifecycle, RuleRegistry
from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import InheritanceCertainty


from odoo_migrator.migration_knowledge.versioned_knowledge import (
    get_ambiguous_renamed_fields,
    get_direct_renamed_fields,
    get_model_renames,
    get_module_remaps,
    get_related_renames,
    get_removed_core_fields,
    get_removed_or_renamed_sql_tables,
    get_sql_legacy_field_map,
    get_sql_legacy_tokens,
    get_unknown_field_parameters,
    get_view_inherit_remaps,
    get_xml_ref_remaps,
    remap_field_path,
)

REMOVED_OR_MOVED_METHODS: dict[str, str] = {
    "_attendance_action_change": "Review the Odoo 19 attendance action API.",
    "_prepare_reconciliation_single_partial": "Review the reconciliation API replacement.",
    "_get_inventory_move_values": "Review stock valuation move preparation APIs.",
    "_apply_inventory": "Review the Odoo 19 inventory application flow.",
    "product_price_update_before_done": "Review stock valuation price update hooks.",
    "_dynamic_lines_generator": "Review account move dynamic line generation APIs.",
}


REMOVED_CORE_FIELDS: dict[tuple[str, str], str] = get_removed_core_fields(19)
ODOO19_UNKNOWN_FIELD_PARAMETERS = get_unknown_field_parameters(19)
DIRECT_RENAMED_FIELDS: dict[tuple[str, str], str] = get_direct_renamed_fields(19)
AMBIGUOUS_RENAMED_FIELDS: dict[str, str] = get_ambiguous_renamed_fields(19)
SQL_LEGACY_TOKENS: tuple[str, ...] = get_sql_legacy_tokens(19)
SQL_LEGACY_FIELD_MAP: dict[tuple[str, str], tuple[str, str]] = get_sql_legacy_field_map(19)


SQL_TABLE_MODEL_MAP: dict[str, str] = {
    "stock_valuation_layer": "stock.valuation.layer",
    "account_account": "account.account",
    "account_move_line": "account.move.line",
    "stock_move": "stock.move",
    "stock_move_line": "stock.move.line",
}


_MAGIC_ORM_FIELDS = frozenset({"id", "create_date", "create_uid", "write_date", "write_uid", "display_name"})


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


_REMOVED_COMPANY_OUTSTANDING_ACCOUNT_FIELDS = frozenset(
    {
        "account_journal_payment_debit_account_id",
        "account_journal_payment_credit_account_id",
    }
)


_QWEB_PARTNER_MOBILE_RE = re.compile(r"\b(?:partner_id|partner_shipping_id|partner_invoice_id)\.mobile\b")


def _hasclass(context: Any, *cls: str) -> bool:
    """Check if the context node has all given CSS classes (Odoo XPath extension)."""
    node = getattr(context, "context_node", None)
    if node is None or not hasattr(node, "attrib"):
        return False
    node_classes = set((node.attrib.get("class") or "").split())
    return node_classes.issuperset(cls)


try:
    _xpath_utils = etree.FunctionNamespace(None)
    _xpath_utils["hasclass"] = _hasclass
except Exception:
    pass


def _resolve_effective_xml_view_model(
    obs_ctx: dict[str, Any],
    context: dict[str, Any],
    target_index: TargetSourceIndex | None = None,
) -> str | None:
    """Resolve the effective model of an XML view/subview element, accounting for embedded relational subviews."""
    enclosing_field = obs_ctx.get("enclosing_field")
    if enclosing_field:
        view_model = obs_ctx.get("view_model")
        if view_model:
            return str(view_model)
        outer_model = obs_ctx.get("outer_view_model")
        if outer_model:
            project_comodels = context.get("project_field_comodels") or {}
            comodel = project_comodels.get((str(outer_model), str(enclosing_field)))
            if comodel:
                return str(comodel)
            if target_index is not None:
                exists, _, defs = target_index.model_has_field(str(outer_model), str(enclosing_field))
                comodels = {d.comodel for d in defs if d.comodel}
                if exists and len(comodels) == 1:
                    return str(next(iter(comodels)))
        return None
    view_model = obs_ctx.get("view_model")
    return str(view_model) if view_model else None


def _sql_select_columns(query: str) -> list[str]:
    """Extract simple SELECT column names for schema evidence without rewriting SQL."""
    match = re.search(r"\bselect\s+(.*?)\s+from\s+", query, re.IGNORECASE | re.DOTALL)
    if not match:
        return []
    columns: list[str] = []
    for raw in match.group(1).split(","):
        item = raw.strip()
        if not item or item == "*":
            continue
        item = re.sub(r"\s+as\s+\w+$", "", item, flags=re.IGNORECASE).strip()
        item = item.split(".")[-1].strip('"` ')
        if re.fullmatch(r"[A-Za-z_]\w*", item):
            columns.append(item)
    return columns



def _resolve_visible_dependencies(
    module_name: str | None,
    declared_deps: set[str] | list[str] | tuple[str, ...],
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> set[str]:
    """Compute transitive dependency closure across both project addons and target core modules."""
    visible: set[str] = {"base"}
    if module_name:
        visible.add(module_name)
    queue: list[str] = []
    for dep in declared_deps:
        if dep and dep not in visible:
            visible.add(dep)
            queue.append(dep)
    project_deps_map = context.get("project_dependencies") or {}
    while queue:
        dep = queue.pop(0)
        for sub in project_deps_map.get(dep) or ():
            if sub and sub not in visible:
                visible.add(sub)
                queue.append(sub)
        if target_index is not None:
            for sub in target_index.module_dependency_closure(dep):
                if sub and sub not in visible:
                    visible.add(sub)
                    queue.append(sub)
    return visible


def _compose_project_view_arch(
    parent_xmlid: str,
    target_index: TargetSourceIndex | None,
    project_views: dict[str, Any],
    selector: str = "",
) -> str | None:
    """Resolve multi-tier inherited view chains across both project_views and target_index onto a primary view arch."""
    if target_index is None and not project_views:
        return None
    chain: list[str] = []
    seen: set[str] = set()
    cur: str | None = parent_xmlid
    while cur and cur not in seen and len(seen) < 16:
        seen.add(cur)
        pv = project_views.get(cur) if project_views else None
        if isinstance(pv, dict):
            arch = (pv.get("arch") or "").strip()
            inherit_id = (pv.get("inherit_id") or "").strip() or None
            if not inherit_id:
                base_arch = arch
                cur = None
                break
            chain.append(arch)
            cur = inherit_id
            continue
        if target_index is None:
            return None
        view_info = target_index.get_view(cur)
        if view_info is None:
            return None
        arch = (getattr(view_info, "arch", "") or "").strip()
        inherit_id = (getattr(view_info, "inherit_id", None) or "").strip() or None
        if not inherit_id:
            base_arch = arch
            cur = None
            break
        chain.append(arch)
        cur = inherit_id
    else:
        return None

    if not base_arch:
        return None
    if not chain:
        return base_arch

    try:
        ns = etree.FunctionNamespace(None)
        ns["hasclass"] = _hasclass
        parser = etree.XMLParser(recover=False)
        root = etree.fromstring(base_arch.encode("utf-8"), parser=parser)
        shorthand_unique_tags = {"notebook", "sheet", "header", "footer", "chatter"}
        shorthand_named_tags = {"field", "group", "page", "button", "div", "filter", "separator", "label"}

        def _locate_spec_targets(tree_obj: Any, spec_el: Any) -> list[Any] | None:
            if spec_el.tag == "xpath":
                expr = (spec_el.get("expr") or "").strip()
                if not expr:
                    return None
                res = tree_obj.xpath(expr)
                return res if isinstance(res, list) else None
            if spec_el.tag in shorthand_named_tags and spec_el.get("name"):
                sname = spec_el.get("name")
                res = tree_obj.xpath(f".//{spec_el.tag}[@name='{sname}']")
                return res if isinstance(res, list) else None
            if spec_el.tag in shorthand_unique_tags and spec_el.get("position"):
                res = tree_obj.xpath(f".//{spec_el.tag}")
                return res if isinstance(res, list) else None
            return None

        for delta_arch in reversed(chain):
            if not delta_arch:
                continue
            try:
                delta_root = etree.fromstring(delta_arch.encode("utf-8"), parser=parser)
            except etree.XMLSyntaxError:
                delta_root = etree.fromstring(f"<data>{delta_arch}</data>".encode("utf-8"), parser=parser)
            if delta_root.tag == "data":
                specs = list(delta_root)
            elif delta_root.tag == "xpath" or delta_root.get("position"):
                specs = [delta_root]
            else:
                specs = list(delta_root)
            tree = etree.ElementTree(root)
            for spec in specs:
                if not isinstance(spec.tag, str):
                    continue
                pos = (spec.get("position") or "inside").strip()
                if pos == "move":
                    continue
                targets = _locate_spec_targets(tree, spec)
                if targets is None:
                    return None
                if not targets:
                    if pos == "replace":
                        return None
                    spec_xml = etree.tostring(spec, encoding="unicode")
                    last_step = selector.rsplit("/", 1)[-1] if selector else ""
                    leaf_tag = re.split(r"[\[\s]", last_step, maxsplit=1)[0] if last_step else ""
                    if not leaf_tag or leaf_tag == "*" or f"<{leaf_tag}" in spec_xml:
                        return None
                    continue
                target = targets[0]
                if pos == "attributes":
                    for attr_el in spec:
                        if isinstance(attr_el.tag, str) and attr_el.tag == "attribute" and attr_el.get("name"):
                            target.set(attr_el.get("name"), attr_el.text or "")
                    continue
                children: list[Any] = []
                for child_el in list(spec):
                    if isinstance(child_el.tag, str) and (child_el.get("position") or "").strip() == "move":
                        move_targets = _locate_spec_targets(tree, child_el)
                        if move_targets:
                            moved_node = move_targets[0]
                            if moved_node is not target and moved_node.getparent() is not None:
                                children.append(moved_node)
                        continue
                    children.append(child_el)
                parent = target.getparent()
                if pos == "inside":
                    for ch in children:
                        target.append(ch)
                elif pos == "after" and parent is not None:
                    for ch in children:
                        if ch.getparent() is parent:
                            parent.remove(ch)
                    idx = list(parent).index(target) + 1
                    for offset, ch in enumerate(children):
                        parent.insert(idx + offset, ch)
                elif pos == "before" and parent is not None:
                    for ch in children:
                        if ch.getparent() is parent:
                            parent.remove(ch)
                    idx = list(parent).index(target)
                    for offset, ch in enumerate(children):
                        parent.insert(idx + offset, ch)
                elif pos == "replace" and parent is not None:
                    for ch in children:
                        if ch.getparent() is parent and ch is not target:
                            parent.remove(ch)
                    idx = list(parent).index(target)
                    for offset, ch in enumerate(children):
                        parent.insert(idx + offset, ch)
                    parent.remove(target)
                else:
                    return None
        return etree.tostring(root, encoding="unicode")
    except Exception:
        return None
