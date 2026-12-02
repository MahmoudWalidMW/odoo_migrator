import ast
import re
from lxml import etree
from .models import Observation, ResolutionCertainty, SourceSpan, normalized


def _hasclass(context, *cls):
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

WELL_KNOWN_SUBVIEW_FIELD_COMODELS: dict[tuple[str | None, str], str] = {
    ("stock.picking", "move_ids"): "stock.move",
    ("stock.picking", "move_ids_without_package"): "stock.move",
    (None, "move_ids"): "stock.move",
    (None, "move_ids_without_package"): "stock.move",
    (None, "move_line_ids"): "stock.move.line",
    (None, "move_line_ids_without_package"): "stock.move.line",
    ("purchase.order", "order_line"): "purchase.order.line",
    (None, "purchase_lines"): "purchase.order.line",
    ("sale.order", "order_line"): "sale.order.line",
    ("account.move", "invoice_line_ids"): "account.move.line",
    ("account.move", "line_ids"): "account.move.line",
}


_VIEW_EXPR_BUILTINS = frozenset({
    "True", "False", "None", "context", "uid", "id", "parent",
    "active_id", "active_ids", "active_model", "env", "user",
    "today", "now", "datetime", "date", "time", "relativedelta",
    "len", "bool", "int", "str", "float", "list", "dict", "set",
    "tuple", "any", "all", "sum", "min", "max", "abs", "round",
})


def _extract_view_expr_identifiers(expr: str) -> list[str]:
    """Return top-level field-like identifier names referenced in an Odoo 17+ view expression."""
    stripped = (expr or "").strip()
    if not stripped or stripped in {"0", "1", "True", "False"}:
        return []
    try:
        tree = ast.parse(stripped, mode="eval")
    except SyntaxError:
        return []
    call_funcs = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    names: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and id(n) not in call_funcs:
            if n.id not in _VIEW_EXPR_BUILTINS:
                names.add(n.id)
    return sorted(names)


def _extract_view_ids_eval_tree_modes(eval_val: str) -> list[str]:
    """Return 'view_mode' string values containing 'tree' from a view_ids eval expression."""
    try:
        tree = ast.parse(eval_val, mode="eval")
    except SyntaxError:
        return []
    matched: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if (
                    isinstance(k, ast.Constant)
                    and k.value == "view_mode"
                    and isinstance(v, ast.Constant)
                    and isinstance(v.value, str)
                ):
                    modes = [m.strip() for m in v.value.split(",") if m.strip()]
                    if "tree" in modes:
                        matched.append(v.value)
    return matched


class XmlScanner:
    @staticmethod
    def scan_text(text, module, file, scope="runtime"):
        try: root = etree.fromstring(text.encode(), etree.XMLParser(recover=False, remove_comments=False))
        except etree.XMLSyntaxError as error:
            return [Observation("SOURCE_PARSE_ERROR", module, file, scope, {"message": str(error.error_log.last_error.message)}, SourceSpan(error.position[0], error.position[1]), {}, ResolutionCertainty.UNKNOWN, "xml_lxml")]
        result=[]
        def context(node):
            record = node if node.tag == "record" else next((parent for parent in node.iterancestors() if parent.tag == "record"), None)
            if record is None:
                tmpl = node if node.tag == "template" else next((parent for parent in node.iterancestors() if parent.tag == "template"), None)
                if tmpl is not None:
                    return {
                        "view_xmlid": tmpl.get("id"),
                        "record_model": "ir.ui.view",
                        "parent_xmlid": (tmpl.get("inherit_id") or "").strip() or None,
                        "qweb_template": True,
                        "template_primary": tmpl.get("primary"),
                    }
                return {}
            values = {
                "view_xmlid": record.get("id"),
                "record_model": record.get("model"),
                "view_arch": node.tag != "record" and any(
                    parent.tag == "field" and parent.get("name") == "arch"
                    for parent in node.iterancestors()
                ),
            }
            for field in record.findall("field"):
                if field.get("name") == "model": values["view_model"] = (field.text or "").strip()
                elif field.get("name") == "name": values["view_name"] = (field.text or "").strip()
                elif field.get("name") == "inherit_id": values["parent_xmlid"] = field.get("ref") or (field.text or "").strip()
            if values.get("view_arch"):
                ancestors = [node] + list(node.iterancestors())
                for anc in node.iterancestors():
                    if anc.tag == "field" and anc.get("name") == "arch":
                        break
                    if anc.tag in {"list", "tree", "form", "kanban", "search"}:
                        values["view_container_tag"] = anc.tag
                        break
                    if anc.tag == "xpath" and anc.get("expr"):
                        expr_s = anc.get("expr") or ""
                        last_tags = re.findall(r"(?://|/)(tree|list|form|kanban|search)\b", expr_s)
                        if last_tags:
                            values["view_container_tag"] = last_tags[-1]
                            break
                for idx, el in enumerate(ancestors):
                    if el.tag == "field" and el.get("name") == "arch":
                        break
                    enclosing_field = None
                    if el.tag in {"list", "tree", "form", "kanban"} and idx + 1 < len(ancestors):
                        parent_el = ancestors[idx + 1]
                        if parent_el.tag == "field" and parent_el.get("name") and parent_el.get("name") != "arch":
                            enclosing_field = parent_el.get("name")
                        elif parent_el.tag == "xpath" and parent_el.get("expr"):
                            m_parent = re.search(
                                r"field\[@name=['\"]([^'\"]+)['\"]\]\s*$",
                                (parent_el.get("expr") or "").strip(),
                            )
                            if m_parent:
                                enclosing_field = m_parent.group(1)
                    elif el.tag == "xpath" and el is not node and el.get("expr"):
                        sub_matches = re.findall(
                            r"field\[@name=['\"]([^'\"]+)['\"]\](?://|/)(?:tree|list|form|kanban)\b",
                            el.get("expr") or "",
                        )
                        if sub_matches:
                            enclosing_field = sub_matches[-1]
                    if enclosing_field:
                        outer_model = values.get("view_model")
                        values["enclosing_field"] = enclosing_field
                        values["outer_view_model"] = outer_model
                        subview_model = (
                            WELL_KNOWN_SUBVIEW_FIELD_COMODELS.get((outer_model, enclosing_field))
                            or WELL_KNOWN_SUBVIEW_FIELD_COMODELS.get((None, enclosing_field))
                        )
                        values["view_model"] = subview_model
                        break
            return values
        def add(kind, node, data): result.append(Observation(kind,module,file,scope,data,SourceSpan(node.sourceline or 1),context(node),ResolutionCertainty.KNOWN,"xml_lxml"))
        if isinstance(root.tag, str) and root.tag == "openerp":
            result.append(Observation("LEGACY_OPENERP_ROOT", module, file, scope, {"tag": "openerp"}, SourceSpan(root.sourceline or 1), {}, ResolutionCertainty.KNOWN, "xml_lxml"))
        for node in root.iter():
            if not isinstance(node.tag, str): continue
            a=node.attrib
            if node.tag == "record":
                rec_data = {"id":a.get("id"),"model":a.get("model")}
                if a.get("model") == "ir.ui.view":
                    arch_str = ""
                    inherit_id = None
                    view_model = ""
                    arch_field = None
                    for field_node in node.findall("field"):
                        fname = field_node.get("name")
                        if fname == "model":
                            view_model = (field_node.text or "").strip()
                        elif fname == "inherit_id":
                            inherit_id = (field_node.get("ref") or field_node.text or "").strip() or None
                        elif fname == "arch":
                            arch_field = field_node
                            inner_els = [el for el in field_node if isinstance(el.tag, str)]
                            if inner_els:
                                raw_arch = "".join(etree.tostring(el, encoding="unicode").strip() for el in inner_els)
                                arch_str = re.sub(r"<(/?)tree\b", r"<\1list", raw_arch)
                            else:
                                arch_str = field_node.text or ""
                    rec_data["arch"] = arch_str
                    rec_data["inherit_id"] = inherit_id
                    if (
                        arch_field is not None
                        and inherit_id in {
                            "web.assets_backend",
                            "web.assets_frontend",
                            "web.assets_common",
                            "web.assets_qweb",
                            "point_of_sale.assets",
                            "web.report_assets_common",
                        }
                        and any(isinstance(el.tag, str) and el.tag in {"script", "link"} for el in arch_field.iter())
                    ):
                        add("XML_LEGACY_ASSET_TEMPLATE", node, {"id": a.get("id"), "inherit_id": inherit_id})
                    if arch_field is not None and (view_model == "res.config.settings" or (inherit_id and "res_config_settings" in inherit_id)):
                        legacy_pane_classes = {
                            "app_settings_block",
                            "o_settings_container",
                            "o_setting_left_pane",
                            "o_setting_right_pane",
                        }
                        has_legacy_pane = any(
                            isinstance(el.tag, str)
                            and (
                                (
                                    el.tag == "div"
                                    and bool(legacy_pane_classes.intersection((el.get("class") or "").split()))
                                )
                                or (
                                    el.tag == "xpath"
                                    and any(
                                        tok in (el.get("expr") or "")
                                        for tok in ("app_settings_block", "o_settings_container", "@data-key")
                                    )
                                )
                            )
                            for el in arch_field.iter()
                        )
                        has_shorthand_div = any(
                            isinstance(el.tag, str) and el.tag == "div" and el.get("position") and (el.get("id") or el.get("name"))
                            for el in arch_field.iter()
                        )
                        if has_legacy_pane or has_shorthand_div:
                            add("RES_CONFIG_SETTINGS_LEGACY", node, {
                                "id": a.get("id"),
                                "inherit_id": inherit_id,
                                "has_legacy_pane": has_legacy_pane,
                                "has_shorthand_div": has_shorthand_div,
                            })
                add("XML_RECORD",node,rec_data)
            if node.tag == "report":
                add("REPORT_TAG", node, dict(a))
            if node.tag == "record":
                rec_id = (a.get("id") or "").strip()
                if "." in rec_id:
                    target_mod = rec_id.split(".", 1)[0]
                    if target_mod and target_mod != module:
                        add("XML_RECORD_UPDATE_EXT", node, {"xmlid": rec_id, "target_module": target_mod, "model": a.get("model")})
            if node.tag == "field":
                add("XML_FIELD",node,{"name":a.get("name"),"position":a.get("position"),"attrs":a.get("attrs"),"states":a.get("states"),"invisible":a.get("invisible"),"column_invisible":a.get("column_invisible"),"readonly":a.get("readonly"),"required":a.get("required"),"groups":a.get("groups"),"domain":a.get("domain"),"filter_domain":a.get("filter_domain"),"context":a.get("context"),"ref":a.get("ref"),"eval":a.get("eval"),"text":(node.text or "").strip() or None})
                parent_rec = next((p for p in node.iterancestors() if p.tag == "record"), None)
                parent_model = parent_rec.get("model") if parent_rec is not None else None
                if a.get("name") == "model" and parent_model == "ir.ui.view":
                    add("VIEW_MODEL", node, {"model": (node.text or "").strip()})
                if a.get("name") == "type" and (parent_model == "ir.ui.view" or (parent_rec is not None and parent_rec.find("field[@name='arch']") is not None)):
                    val = (node.text or "").strip()
                    if val:
                        add("VIEW_TYPE_FIELD", node, {"value": val, "record_id": parent_rec.get("id") if parent_rec is not None else None})
                if a.get("ref"):
                    add("XML_FIELD_REF", node, {"name": a.get("name"), "ref": a.get("ref").strip(), "parent_model": parent_model})
                if a.get("eval"):
                    eval_val = a.get("eval").strip()
                    for m_ref in re.findall(r"ref\(\s*['\"]([^'\"]+)['\"]\s*\)", eval_val):
                        add("XML_FIELD_REF", node, {"name": a.get("name"), "ref": m_ref.strip(), "parent_model": parent_model, "in_eval": True})
                    if re.fullmatch(r"[A-Za-z_]\w*", eval_val) and eval_val not in {"True", "False", "None"}:
                        add("XML_FIELD_EVAL_BARE_REF", node, {"name": a.get("name"), "identifier": eval_val, "parent_model": parent_model})
                if a.get("name") == "view_mode" and parent_model in ("ir.actions.act_window", "ir.actions.act_window.view", None):
                    val = (node.text or "").strip()
                    if val:
                        add("ACT_WINDOW_VIEW_MODE", node, {"value": val, "record_id": parent_rec.get("id") if parent_rec is not None else None, "record_model": parent_model})
                if a.get("name") == "view_ids" and a.get("eval") and parent_model in ("ir.actions.act_window", None):
                    tree_modes = _extract_view_ids_eval_tree_modes(a.get("eval").strip())
                    if tree_modes:
                        add(
                            "ACT_WINDOW_VIEW_MODE",
                            node,
                            {
                                "value": tree_modes[0],
                                "values": tree_modes,
                                "source_kind": "view_ids_eval",
                                "record_id": parent_rec.get("id") if parent_rec is not None else None,
                                "record_model": parent_model,
                            },
                        )
                if a.get("name") == "target" and parent_model in ("ir.actions.act_window", None):
                    val = (node.text or "").strip()
                    if val:
                        add("ACT_WINDOW_TARGET", node, {"value": val, "record_id": parent_rec.get("id") if parent_rec is not None else None})
                if a.get("name") in {"numbercall", "doall"} and parent_model == "ir.cron":
                    add("CRON_FIELD", node, {"name": a.get("name"), "record_id": parent_rec.get("id") if parent_rec is not None else None})
            if "groups" in a and a.get("groups"):
                add("XML_ELEMENT_GROUPS", node, {"groups": a.get("groups").strip(), "tag": node.tag})
            if node.tag == "xpath": add("XPATH",node,{"selector":a.get("expr"),"position":a.get("position")})
            if node.tag in {"form","list","tree","search"}:
                decorations = {k: v for k, v in a.items() if k.startswith("decoration-")}
                node_data = {"tag": node.tag}
                if decorations:
                    node_data["decorations"] = decorations
                if "editable" in a:
                    node_data["editable"] = a.get("editable")
                add("VIEW_NODE",node,node_data)
            if node.tag != "field" and ("attrs" in a or "states" in a): add("XML_ELEMENT",node,{"tag":node.tag,"attrs":a.get("attrs"),"states":a.get("states")})
            if node.tag == "attribute" and a.get("name") in ("attrs", "states") and (node.text or "").strip():
                attr_kind = a.get("name")
                add("XML_ELEMENT", node, {"tag": "attribute", "attrs": (node.text or "").strip() if attr_kind == "attrs" else None, "states": (node.text or "").strip() if attr_kind == "states" else None})
            if not any(p.tag == "templates" for p in node.iterancestors()):
                for expr_attr in ("invisible", "readonly", "required", "column_invisible"):
                    expr_val = a.get(expr_attr)
                    if expr_val:
                        idents = _extract_view_expr_identifiers(expr_val)
                        if idents:
                            add("XML_VIEW_EXPR_IDENTIFIERS", node, {"tag": node.tag, "attr": expr_attr, "expr": expr_val, "identifiers": idents})
                if node.tag == "attribute" and a.get("name") in ("invisible", "readonly", "required", "column_invisible") and (node.text or "").strip():
                    idents = _extract_view_expr_identifiers(node.text or "")
                    if idents:
                        add("XML_VIEW_EXPR_IDENTIFIERS", node, {"tag": "attribute", "attr": a.get("name"), "expr": (node.text or "").strip(), "identifiers": idents})
                ctx_node = context(node)
                if ctx_node.get("record_model") == "ir.ui.view" and ctx_node.get("view_arch"):
                    ctx_attr = a.get("context") or ""
                    if ctx_attr and re.search(r"(?<!['\"])\bactive_id\b(?!['\"\s]*:)", ctx_attr):
                        add("XML_VIEW_CONTEXT_ACTIVE_ID", node, {"tag": node.tag, "attr": "context", "expr": ctx_attr})
                    elif node.tag == "attribute" and a.get("name") == "context" and (node.text or "").strip():
                        ctx_text = (node.text or "").strip()
                        if re.search(r"(?<!['\"])\bactive_id\b(?!['\"\s]*:)", ctx_text):
                            add("XML_VIEW_CONTEXT_ACTIVE_ID", node, {"tag": "attribute", "attr": "context", "expr": ctx_text})
            if node.tag == "menuitem":
                for ref_attr in ("parent", "action"):
                    ref_val = (a.get(ref_attr) or "").strip()
                    if "." in ref_val:
                        target_mod, _ = ref_val.split(".", 1)
                        if target_mod:
                            add(
                                "XML_MENUITEM_EXT_REF",
                                node,
                                {
                                    "attr": ref_attr,
                                    "xmlid": ref_val,
                                    "target_module": target_mod,
                                    "menu_id": a.get("id"),
                                },
                            )
            if node.tag == "act_window":
                add("XML_ACT_WINDOW_SHORTCUT", node, {"id": a.get("id"), "attrs": dict(a)})
            if node.tag == "div" and "oe_chatter" in (a.get("class") or "").split():
                add("VIEW_CHATTER", node, {"class": a.get("class")})
            if node.tag == "group" and ("expand" in a or "string" in a) and any(p.tag == "search" for p in node.iterancestors()):
                add("SEARCH_GROUP", node, {"expand": a.get("expand"), "string": a.get("string")})
            if a.get("t-name") == "kanban-box":
                add("KANBAN_TEMPLATE", node, {"tag": node.tag, "t-name": "kanban-box"})
            if node.tag == "template":
                add("QWEB_TEMPLATE",node,{"id":a.get("id"), "inherit_id":a.get("inherit_id"), "primary":a.get("primary")})
                if a.get("inherit_id"):
                    inh_val = a.get("inherit_id").strip()
                    add("VIEW_INHERIT_ID", node, {"parent_xmlid": inh_val, "tag": "template", "template_id": a.get("id")})
                    if inh_val in {
                        "web.assets_backend",
                        "web.assets_frontend",
                        "web.assets_common",
                        "web.assets_qweb",
                        "point_of_sale.assets",
                        "web.report_assets_common",
                    } and any(isinstance(el.tag, str) and el.tag in {"script", "link"} for el in node.iter()):
                        add("XML_LEGACY_ASSET_TEMPLATE", node, {"id": a.get("id"), "inherit_id": inh_val})
            if node.tag == "t" and a.get("t-inherit") and "t-inherit-mode" not in a:
                add(
                    "OWL_TEMPLATE_MISSING_INHERIT_MODE",
                    node,
                    {"t_name": a.get("t-name"), "t_inherit": a.get("t-inherit")},
                )
            if node.tag == "t" and "t-slot" in a and "t-set-slot" not in a and any(p.tag == "templates" for p in node.iterancestors()):
                parent_el = node.getparent()
                if (
                    parent_el is not None
                    and isinstance(parent_el.tag, str)
                    and parent_el.tag[:1].isupper()
                    and (any(isinstance(ch.tag, str) for ch in node) or bool((node.text or "").strip()))
                ):
                    add(
                        "OWL_LEGACY_SLOT_PASSING",
                        node,
                        {"slot_name": a.get("t-slot"), "component_tag": parent_el.tag},
                    )
            for key in ("t-if", "t-elif", "t-foreach", "t-field", "t-esc", "t-out", "t-raw"):
                if key in a:
                    qweb_data = {key: a[key]}
                    if key == "t-esc":
                        qweb_data["has_t_out"] = "t-out" in a
                    if key == "t-raw":
                        qweb_data["in_owl_templates"] = any(p.tag == "templates" for p in node.iterancestors())
                    add("QWEB_"+key[2:].upper().replace("-","_"), node, qweb_data)
            if node.tag == "field" and a.get("name") == "inherit_id": add("VIEW_INHERIT_ID",node,{"parent_xmlid":a.get("ref") or (node.text or "").strip()})
        for idx, line in enumerate(text.splitlines(), start=1):
            if "stock.valuation.layer" in line and ("Neutralized" in line or "[Odoo 19 Migration]" in line or "<!--" in line):
                result.append(Observation(
                    "NEUTRALIZED_CODE",
                    module,
                    file,
                    scope,
                    {"marker": "stock.valuation.layer", "line_text": line.strip()},
                    SourceSpan(idx, 0),
                    {"model": "stock.valuation.layer"},
                    ResolutionCertainty.KNOWN,
                    "xml_comment",
                ))
                break
        return normalized(result)
