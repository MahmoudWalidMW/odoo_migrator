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
            record = node if node.tag == "record" else next((parent for parent in node.iterancestors() if parent.tag == "record" and parent.get("model") == "ir.ui.view"), None)
            if record is None: return {}
            values = {"view_xmlid": record.get("id"), "record_model": record.get("model")}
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
            if node.tag == "field": add("XML_FIELD",node,{"name":a.get("name"),"position":a.get("position"),"attrs":a.get("attrs"),"states":a.get("states"),"invisible":a.get("invisible"),"readonly":a.get("readonly"),"required":a.get("required"),"groups":a.get("groups"),"domain":a.get("domain"),"context":a.get("context")})
            if node.tag == "xpath": add("XPATH",node,{"selector":a.get("expr"),"position":a.get("position")})
            if node.tag in {"form","list","tree","search"}: add("VIEW_NODE",node,{"tag":node.tag})
            if node.tag != "field" and ("attrs" in a or "states" in a): add("XML_ELEMENT",node,{"tag":node.tag,"attrs":a.get("attrs"),"states":a.get("states")})
            if node.tag == "template": add("QWEB_TEMPLATE",node,{"id":a.get("id")})
            for key in ("t-if","t-foreach","t-field"):
                if key in a: add("QWEB_"+key[2:].upper().replace("-","_"),node,{key:a[key]})
            if node.tag == "field" and a.get("name") == "inherit_id": add("VIEW_INHERIT_ID",node,{"parent_xmlid":a.get("ref") or (node.text or "").strip()})
        return normalized(result)
