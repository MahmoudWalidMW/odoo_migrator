"""Domain-grouped safe XML migration rewriters."""

import re
from typing import Any
from lxml import etree

from odoo_migrator.domain.finding import Finding
from odoo_migrator.migration_knowledge.versioned_knowledge import (
    candidate_xpath_replacements as _candidate_xpath_replacements,
    get_view_inherit_remaps,
)
from odoo_migrator.rules.registry import RuleDefinition
from ...models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from ..xml_attrs_states import _find_attr_span_in_tag, _find_opening_tag_span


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


_KNOWN_VIEW_INHERIT_REMAPS: dict[str, str] = get_view_inherit_remaps(19)


def _resolve_parent_view_root(
    parent_xmlid: str,
    context: dict[str, Any],
) -> etree._Element | None:
    target_index = context.get("target_index")
    arch_str = ""
    if target_index is not None:
        view_info = target_index.get_view(parent_xmlid)
        if view_info is not None:
            arch_str = getattr(view_info, "arch", "") or ""
    if not arch_str:
        project_views = context.get("project_views") or {}
        pv = project_views.get(parent_xmlid)
        if isinstance(pv, dict):
            arch_str = pv.get("arch", "") or ""
    if not arch_str:
        return None
    try:
        parser = etree.XMLParser(recover=False)
        root = etree.fromstring(arch_str.encode("utf-8"), parser=parser)
        if root.tag in ("data", "xpath"):
            return None
        return root
    except Exception:
        return None


def generate_xml_xpath_remap_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Safely rewrite broken XPath expressions when a verified Odoo 19 target replacement matches the parent view."""
    try:
        parser = etree.XMLParser(recover=False, remove_blank_text=False)
        root = etree.fromstring(original_text.encode("utf-8"), parser=parser)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Source XML is malformed: {exc}",
            finding_id=finding.id,
        )

    target_xpath = None
    for elem in root.iter("xpath"):
        if elem.sourceline == finding.start_line and elem.get("expr"):
            target_xpath = elem
            break

    if target_xpath is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <xpath expr='...'> element found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    expr = target_xpath.get("expr", "")
    parent_xmlid = ""
    record = next(
        (p for p in target_xpath.iterancestors() if p.tag == "record" and p.get("model") == "ir.ui.view"),
        None,
    )
    if record is not None:
        for f_node in record.findall("field"):
            if f_node.get("name") == "inherit_id":
                parent_xmlid = f_node.get("ref") or (f_node.text or "").strip()
                break
    if not parent_xmlid:
        for ev in finding.evidence:
            if isinstance(ev.metadata, dict) and ev.metadata.get("parent_xmlid"):
                parent_xmlid = str(ev.metadata["parent_xmlid"])
                break

    mod_name = (finding.metadata or {}).get("module") or ""
    if parent_xmlid and "." not in parent_xmlid and mod_name:
        parent_xmlid = f"{mod_name}.{parent_xmlid}"

    parent_root = _resolve_parent_view_root(parent_xmlid, context) if parent_xmlid else None
    target_version = int(context.get("target_version", 19))
    verified_expr: str | None = None
    verified_reason: str = ""

    if parent_root is not None:
        parent_tree = etree.ElementTree(parent_root)
        for cand_expr, cand_reason in _candidate_xpath_replacements(expr, parent_xmlid, target_version=target_version):
            try:
                matched = parent_tree.xpath(cand_expr)
                if isinstance(matched, list) and len(matched) >= 1:
                    if cand_reason.startswith("Simplify brittle container") and len(matched) != 1:
                        continue
                    verified_expr = cand_expr
                    verified_reason = cand_reason
                    break
            except Exception:
                continue

    if verified_expr is None and target_version >= 18 and record is not None and re.search(r"(^|/)tree(?=$|/|\[)", expr):
        expr_list = re.sub(r"(^|/)tree(?=$|/|\[)", r"\1list", expr)
        if "move_ids" in expr_list and ("@name='quantity_done'" in expr_list or '@name="quantity_done"' in expr_list):
            expr_list = expr_list.replace("@name='quantity_done'", "@name='quantity'").replace('@name="quantity_done"', '@name="quantity"')
            verified_reason = "Rename <tree> step to <list> and 'quantity_done' to 'quantity' in XPath expression"
        else:
            verified_reason = "Rename <tree> step to <list> in XPath expression"
        verified_expr = expr_list

    if verified_expr is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"XPath '{expr}' targets a node removed or restructured in '{parent_xmlid}'; requires manual review.",
            finding_id=finding.id,
        )

    tag_span = _find_opening_tag_span(original_text, finding.start_line, "xpath", required_attr="expr")
    if tag_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate opening <xpath> tag at line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_start, tag_end = tag_span
    tag_text = original_text[tag_start:tag_end]
    attr_span = _find_attr_span_in_tag(tag_text, "expr")
    if attr_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot locate expr attribute in <xpath> opening tag.",
            finding_id=finding.id,
        )

    raw_attr = tag_text[attr_span[0]:attr_span[1]]
    eq_idx = raw_attr.find("=")
    val_part = raw_attr[eq_idx + 1:].strip()
    quote_char = val_part[0] if val_part and val_part[0] in ("'", '"') else '"'
    if quote_char == '"' and '"' in verified_expr and "'" not in verified_expr:
        quote_char = "'"
    elif quote_char == "'" and "'" in verified_expr and '"' not in verified_expr:
        quote_char = '"'

    replacement = f"expr={quote_char}{verified_expr}{quote_char}"
    edit = SourceEdit(
        start_byte=tag_start + attr_span[0],
        end_byte=tag_start + attr_span[1],
        replacement=replacement,
        description=verified_reason,
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("xpath_remapped_and_verified", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_view_inherit_remap_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remap known renamed Odoo 19 parent view XML IDs in <field name='inherit_id' ref='...'/> or <template inherit_id='...'/>."""
    try:
        parser = etree.XMLParser(recover=False, remove_blank_text=False)
        root = etree.fromstring(original_text.encode("utf-8"), parser=parser)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Source XML is malformed: {exc}",
            finding_id=finding.id,
        )

    target_field = None
    target_tag = "field"
    attr_name = "ref"
    for elem in root.iter("field"):
        if elem.sourceline == finding.start_line and elem.get("name") == "inherit_id":
            target_field = elem
            break

    if target_field is None:
        for elem in root.iter("template"):
            if elem.sourceline == finding.start_line and elem.get("inherit_id"):
                target_field = elem
                target_tag = "template"
                attr_name = "inherit_id"
                break

    if target_field is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <field name='inherit_id'> or <template inherit_id='...'> found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    target_version = int(context.get("target_version", 19))
    view_remaps = get_view_inherit_remaps(target_version)
    old_ref = (target_field.get(attr_name) or "").strip()
    if not old_ref or old_ref not in view_remaps:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Missing parent view '{old_ref}' has no known automatic Odoo {target_version} view remapping.",
            finding_id=finding.id,
        )

    new_ref = view_remaps[old_ref]
    target_index = context.get("target_index")
    new_mod = new_ref.split(".", 1)[0] if "." in new_ref else ""
    if (
        target_index is not None
        and target_index.has_module(new_mod)
        and bool(getattr(target_index.data, "xmlids", None))
        and not target_index.has_xmlid(new_ref)
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Mapped parent view '{new_ref}' is not present in the target index.",
            finding_id=finding.id,
        )

    tag_span = _find_opening_tag_span(original_text, finding.start_line, target_tag, required_attr=attr_name)
    if tag_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate opening <{target_tag}> tag at line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_start, tag_end = tag_span
    tag_text = original_text[tag_start:tag_end]
    attr_span = _find_attr_span_in_tag(tag_text, attr_name)
    if attr_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate {attr_name} attribute in <{target_tag}> tag.",
            finding_id=finding.id,
        )

    raw_attr = tag_text[attr_span[0]:attr_span[1]]
    quote_char = "'" if "'" in raw_attr and '"' not in raw_attr else '"'
    replacement = f"{attr_name}={quote_char}{new_ref}{quote_char}"

    edit = SourceEdit(
        start_byte=tag_start + attr_span[0],
        end_byte=tag_start + attr_span[1],
        replacement=replacement,
        description=f"Remap renamed parent view '{old_ref}' to '{new_ref}'",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("view_inherit_id_remapped", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def _convert_setting_box_element(box_el: etree._Element) -> etree._Element:
    """Transform a legacy <div class='... o_setting_box ...'> element into an Odoo 19 <setting> element."""
    setting_el = etree.Element("setting")
    if box_el.get("id"):
        setting_el.set("id", box_el.get("id"))
    if box_el.get("invisible"):
        setting_el.set("invisible", box_el.get("invisible"))
    if box_el.get("groups"):
        setting_el.set("groups", box_el.get("groups"))

    # Find string/title from <span class="o_form_label"> or primary <label>
    label_text = ""
    for span in box_el.xpath(".//span[contains(@class, 'o_form_label')]"):
        txt = "".join(span.itertext()).strip()
        if txt:
            label_text = txt
            break
    if not label_text:
        for lbl in box_el.xpath(".//div[contains(@class, 'o_setting_right_pane')]/label"):
            txt = (lbl.get("string") or "".join(lbl.itertext())).strip()
            if txt:
                label_text = txt
                break
    if label_text:
        setting_el.set("string", label_text)

    # Find help text from <div class="text-muted">
    help_texts: list[str] = []
    for muted in box_el.xpath(".//div[contains(@class, 'text-muted')]"):
        if len(muted) == 0:
            txt = " ".join("".join(muted.itertext()).split())
            if txt:
                help_texts.append(txt)
    if help_texts:
        setting_el.set("help", " ".join(help_texts))

    # Collect left pane fields and right pane content groups / fields
    for left_fld in box_el.xpath("./div[contains(@class, 'o_setting_left_pane')]//field"):
        setting_el.append(etree.fromstring(etree.tostring(left_fld, encoding="unicode")))

    right_panes = box_el.xpath("./div[contains(@class, 'o_setting_right_pane')]")
    if right_panes:
        for rp in right_panes:
            for child in rp:
                if not isinstance(child.tag, str):
                    continue
                c_cls = child.get("class") or ""
                if child.tag == "span" and "o_form_label" in c_cls:
                    continue
                if child.tag == "label" and (
                    (child.get("string") or "".join(child.itertext())).strip() == label_text
                    or not (child.get("string") or "".join(child.itertext())).strip()
                ):
                    continue
                if child.tag == "div" and "text-muted" in c_cls and len(child) == 0:
                    continue
                setting_el.append(etree.fromstring(etree.tostring(child, encoding="unicode")))
    else:
        for child in box_el:
            if isinstance(child.tag, str):
                setting_el.append(etree.fromstring(etree.tostring(child, encoding="unicode")))

    return setting_el


def _transform_res_config_arch_node(arch_el: etree._Element, inherit_id: str) -> None:
    """In-place modernize a res.config.settings <field name='arch'> subtree for Odoo 19."""
    # 1. Convert shorthand <div id="X" position="Y"> / <div name="X" position="Y"> to <xpath>
    for div_el in list(arch_el.xpath(".//div[@position]")):
        pos = div_el.get("position")
        div_id = div_el.get("id")
        div_name = div_el.get("name")
        if div_id or div_name:
            div_el.tag = "xpath"
            if div_id:
                del div_el.attrib["id"]
                div_el.set("expr", f"//block[@id='{div_id}']")
            elif div_name:
                del div_el.attrib["name"]
                div_el.set("expr", f"//block[@name='{div_name}']")
            div_el.attrib.pop("position", None)
            div_el.set("position", pos)

    # 2. Update <xpath expr="..."> expressions targeting legacy res.config.settings divs
    for xp in arch_el.xpath(".//xpath[@expr]"):
        expr = xp.get("expr") or ""
        new_expr = expr
        mod_prefix = (
            inherit_id.split(".", 1)[0]
            if (inherit_id and "." in inherit_id and not inherit_id.startswith("base."))
            else ""
        )
        if expr.strip() in ("//div[hasclass('settings')]", '//div[hasclass("settings")]'):
            new_expr = f"//app[@name='{mod_prefix}']" if mod_prefix else "//form"
        elif "app_settings_block" in expr or "@data-key" in expr:
            m_key = re.search(r"@data-key=['\"]([^'\"]+)['\"]", expr)
            app_name = m_key.group(1) if m_key else mod_prefix
            if "/div[1]" in expr and app_name:
                new_expr = f"//app[@name='{app_name}']/block[1]"
            elif app_name:
                new_expr = f"//app[@name='{app_name}']"
            else:
                new_expr = "//form"
        elif "o_settings_container" in expr:
            if inherit_id == "hr_attendance.res_config_settings_view_form":
                new_expr = "//block[@name='overtime_settings']"
                xp.set("position", "after")
            else:
                new_expr = "//block[1]"
        elif "//div[@id=" in expr or "//div[@name=" in expr:
            new_expr = expr.replace("//div[@id=", "//block[@id=").replace("//div[@name=", "//block[@name=")
        if new_expr != expr:
            xp.set("expr", new_expr)

    # 3. Unwrap <div class="app_settings_block"> inside <xpath>
    for app_div in list(arch_el.xpath(".//div[contains(@class, 'app_settings_block')]")):
        parent = app_div.getparent()
        if parent is not None:
            idx = list(parent).index(app_div)
            for child in list(app_div):
                parent.insert(idx, child)
                idx += 1
            parent.remove(app_div)

    # 4. Convert <h2>Title</h2> + <div class="... o_settings_container ..."> into <block title="Title">
    for cont_div in list(arch_el.xpath(".//div[contains(@class, 'o_settings_container')]")):
        parent = cont_div.getparent()
        prev = cont_div.getprevious()
        title_str = ""
        if prev is not None and isinstance(prev.tag, str) and prev.tag == "h2":
            title_str = "".join(prev.itertext()).strip()
            if parent is not None:
                parent.remove(prev)
        cont_div.tag = "block"
        cont_div.attrib.pop("class", None)
        if title_str:
            cont_div.set("title", title_str)

    # 5. Convert <div class="... o_setting_box ..."> into <setting>
    # If an o_setting_box acts as a layout container containing nested o_setting_box elements,
    # strip o_setting_box from its class so the inner setting boxes become the actual <setting> elements.
    for box in list(arch_el.xpath(".//div[contains(@class, 'o_setting_box')]")):
        if box.xpath(".//div[contains(@class, 'o_setting_box')]"):
            cls = " ".join(c for c in box.get("class", "").split() if c != "o_setting_box")
            if cls:
                box.set("class", cls)
            else:
                box.attrib.pop("class", None)

    for box_div in list(arch_el.xpath(".//div[contains(@class, 'o_setting_box')]")):
        parent = box_div.getparent()
        if parent is not None:
            setting_el = _convert_setting_box_element(box_div)
            idx = list(parent).index(box_div)
            parent.insert(idx, setting_el)
            parent.remove(box_div)
            # If the setting was placed directly under an <xpath expr="//block[...]" position="after"> without an enclosing <block>, wrap in <block>
            if parent.tag == "xpath" and (parent.get("position") in ("after", "before")) and "block" in (parent.get("expr") or ""):
                block_wrapper = etree.Element("block")
                p_idx = list(parent).index(setting_el)
                parent.remove(setting_el)
                block_wrapper.append(setting_el)
                parent.insert(p_idx, block_wrapper)

    # 6. Clean up any remaining legacy o_setting_left_pane / o_setting_right_pane divs
    for pane_div in list(arch_el.xpath(".//div[contains(@class, 'o_setting_left_pane') or contains(@class, 'o_setting_right_pane')]")):
        parent = pane_div.getparent()
        if parent is None:
            continue
        rem_cls = " ".join(
            c for c in pane_div.get("class", "").split()
            if c not in ("o_setting_left_pane", "o_setting_right_pane")
        )
        if rem_cls:
            pane_div.set("class", rem_cls)
        else:
            pane_div.attrib.pop("class", None)
        if not pane_div.attrib:
            idx = list(parent).index(pane_div)
            for child in list(pane_div):
                parent.insert(idx, child)
                idx += 1
            parent.remove(pane_div)


def generate_xml_res_config_settings_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Modernize legacy res.config.settings view XML to Odoo 19 <app>/<block>/<setting> tags."""
    try:
        parser = etree.XMLParser(recover=False, remove_blank_text=True)
        root = etree.fromstring(original_text.encode("utf-8"), parser=parser)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Source XML is malformed: {exc}",
            finding_id=finding.id,
        )

    target_rec = None
    for rec in root.xpath(".//record[@model='ir.ui.view']"):
        if rec.sourceline == finding.start_line:
            target_rec = rec
            break

    if target_rec is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <record model='ir.ui.view'> found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    rec_id = (target_rec.get("id") or "").strip()
    inherit_id = ""
    arch_field = None
    for fld in target_rec.findall("field"):
        if fld.get("name") == "inherit_id":
            inherit_id = (fld.get("ref") or fld.text or "").strip()
        elif fld.get("name") == "arch":
            arch_field = fld

    if arch_field is None or not rec_id:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot locate <field name='arch'> on target settings view record.",
            finding_id=finding.id,
        )

    _transform_res_config_arch_node(arch_field, inherit_id)

    rec_pattern = re.compile(
        rf"([ \t]*)<record\b[^>]*\bid=[\"']{re.escape(rec_id)}[\"'][^>]*>.*?</record>",
        flags=re.DOTALL,
    )
    m_rec = rec_pattern.search(original_text)
    if not m_rec:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate byte span of <record id='{rec_id}'>.",
            finding_id=finding.id,
        )

    rec_slice = m_rec.group(0)
    arch_match = re.search(
        r"([ \t]*<field\b[^>]*\bname=[\"']arch[\"'][^>]*>).*?(</field>)",
        rec_slice,
        flags=re.DOTALL,
    )
    if not arch_match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot locate <field name='arch'> slice inside settings view record.",
            finding_id=finding.id,
        )

    etree.indent(arch_field, space="    ", level=3)
    serialized_arch = etree.tostring(arch_field, encoding="unicode").strip()

    field_open_line = arch_match.group(1)
    m_ws = re.match(r"^([ \t]*)", field_open_line)
    field_indent = m_ws.group(1) if m_ws else "        "

    # Extract inner serialized children of arch_field
    inner_serialized = re.sub(r"^<field\b[^>]*>", "", serialized_arch, count=1)
    inner_serialized = re.sub(r"</field>\s*$", "", inner_serialized, count=1)
    replacement_arch = f"{field_open_line}{inner_serialized}\n{field_indent}</field>"

    start_byte = m_rec.start() + arch_match.start()
    end_byte = m_rec.start() + arch_match.end()

    target_version = int(context.get("target_version", 19))
    edit = SourceEdit(
        start_byte=start_byte,
        end_byte=end_byte,
        replacement=replacement_arch,
        description=f"Modernize res.config.settings view '{rec_id}' to Odoo {target_version} <block>/<setting> tags",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("res_config_settings_modernized", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )
