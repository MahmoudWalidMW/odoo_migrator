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
                for idx, el in enumerate(ancestors):
                    if el.tag == "field" and el.get("name") == "arch":
                        break
                    enclosing_field = None
                    if el.tag in {"list", "tree", "form", "kanban"} and idx + 1 < len(ancestors):
                        parent_el = ancestors[idx + 1]
                        if parent_el.tag == "field" and parent_el.get("name") and parent_el.get("name") != "arch":
                            enclosing_field = parent_el.get("name")
                    elif el.tag == "xpath" and el is not node and el.get("expr"):
                        m_sub = re.search(
                            r"//field\[@name=['\"]([^'\"]+)['\"]\]/(?:tree|list|form|kanban)\b",
                            el.get("expr") or "",
                        )
                        if m_sub:
                            enclosing_field = m_sub.group(1)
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
                                        for tok in ("app_settings_block", "o_settings_container")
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
            if node.tag == "field":
                add("XML_FIELD",node,{"name":a.get("name"),"position":a.get("position"),"attrs":a.get("attrs"),"states":a.get("states"),"invisible":a.get("invisible"),"readonly":a.get("readonly"),"required":a.get("required"),"groups":a.get("groups"),"domain":a.get("domain"),"context":a.get("context"),"ref":a.get("ref"),"eval":a.get("eval"),"text":(node.text or "").strip() or None})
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
                add("VIEW_NODE",node,node_data)
            if node.tag != "field" and ("attrs" in a or "states" in a): add("XML_ELEMENT",node,{"tag":node.tag,"attrs":a.get("attrs"),"states":a.get("states")})
            if node.tag == "attribute" and a.get("name") in ("attrs", "states") and (node.text or "").strip():
                attr_kind = a.get("name")
                add("XML_ELEMENT", node, {"tag": "attribute", "attrs": (node.text or "").strip() if attr_kind == "attrs" else None, "states": (node.text or "").strip() if attr_kind == "states" else None})
            if node.tag == "div" and "oe_chatter" in (a.get("class") or "").split():
                add("VIEW_CHATTER", node, {"class": a.get("class")})
            if node.tag == "group" and ("expand" in a or "string" in a) and any(p.tag == "search" for p in node.iterancestors()):
                add("SEARCH_GROUP", node, {"expand": a.get("expand"), "string": a.get("string")})
            if a.get("t-name") == "kanban-box":
                add("KANBAN_TEMPLATE", node, {"tag": node.tag, "t-name": "kanban-box"})
            if node.tag == "template":
                add("QWEB_TEMPLATE",node,{"id":a.get("id"), "inherit_id":a.get("inherit_id"), "primary":a.get("primary")})
                if a.get("inherit_id"):
                    add("VIEW_INHERIT_ID", node, {"parent_xmlid": a.get("inherit_id").strip(), "tag": "template", "template_id": a.get("id")})
            for key in ("t-if","t-foreach","t-field"):
                if key in a: add("QWEB_"+key[2:].upper().replace("-","_"),node,{key:a[key]})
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
