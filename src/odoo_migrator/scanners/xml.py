import re
from lxml import etree
from .models import Observation, ResolutionCertainty, SourceSpan, normalized

class XmlScanner:
    @staticmethod
    def scan_text(text, module, file, scope="runtime"):
        try: root = etree.fromstring(text.encode(), etree.XMLParser(recover=False, remove_comments=False))
        except etree.XMLSyntaxError as error:
            return [Observation("SOURCE_PARSE_ERROR", module, file, scope, {"message": str(error.error_log.last_error.message)}, SourceSpan(error.position[0], error.position[1]), {}, ResolutionCertainty.UNKNOWN, "xml_lxml")]
        result=[]
        def context(node):
            record = node if node.tag == "record" else next((parent for parent in node.iterancestors() if parent.tag == "record"), None)
            if record is None: return {}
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
            return values
        def add(kind, node, data): result.append(Observation(kind,module,file,scope,data,SourceSpan(node.sourceline or 1),context(node),ResolutionCertainty.KNOWN,"xml_lxml"))
        for node in root.iter():
            if not isinstance(node.tag, str): continue
            a=node.attrib
            if node.tag == "record": add("XML_RECORD",node,{"id":a.get("id"),"model":a.get("model")})
            if node.tag == "field":
                add("XML_FIELD",node,{"name":a.get("name"),"position":a.get("position"),"attrs":a.get("attrs"),"states":a.get("states"),"invisible":a.get("invisible"),"readonly":a.get("readonly"),"required":a.get("required"),"groups":a.get("groups"),"domain":a.get("domain"),"context":a.get("context"),"ref":a.get("ref"),"eval":a.get("eval"),"text":(node.text or "").strip() or None})
                parent_rec = next((p for p in node.iterancestors() if p.tag == "record"), None)
                parent_model = parent_rec.get("model") if parent_rec is not None else None
                if a.get("name") == "model" and parent_model == "ir.ui.view":
                    add("VIEW_MODEL", node, {"model": (node.text or "").strip()})
                if a.get("ref"):
                    add("XML_FIELD_REF", node, {"name": a.get("name"), "ref": a.get("ref").strip(), "parent_model": parent_model})
                if a.get("eval"):
                    eval_val = a.get("eval").strip()
                    for m_ref in re.findall(r"ref\(\s*['\"]([^'\"]+)['\"]\s*\)", eval_val):
                        add("XML_FIELD_REF", node, {"name": a.get("name"), "ref": m_ref.strip(), "parent_model": parent_model, "in_eval": True})
                    if re.fullmatch(r"[A-Za-z_]\w*", eval_val) and eval_val not in {"True", "False", "None"}:
                        add("XML_FIELD_EVAL_BARE_REF", node, {"name": a.get("name"), "identifier": eval_val, "parent_model": parent_model})
                if a.get("name") == "view_mode" and parent_model in ("ir.actions.act_window", None):
                    val = (node.text or "").strip()
                    if val:
                        add("ACT_WINDOW_VIEW_MODE", node, {"value": val, "record_id": parent_rec.get("id") if parent_rec is not None else None, "record_model": parent_model})
                if a.get("name") in {"numbercall", "doall"} and parent_model == "ir.cron":
                    add("CRON_FIELD", node, {"name": a.get("name"), "record_id": parent_rec.get("id") if parent_rec is not None else None})
            if "groups" in a and a.get("groups"):
                add("XML_ELEMENT_GROUPS", node, {"groups": a.get("groups").strip(), "tag": node.tag})
            if node.tag == "xpath": add("XPATH",node,{"selector":a.get("expr"),"position":a.get("position")})
            if node.tag in {"form","list","tree","search"}: add("VIEW_NODE",node,{"tag":node.tag})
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
            if node.tag == "template": add("QWEB_TEMPLATE",node,{"id":a.get("id"), "inherit_id":a.get("inherit_id")})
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
