"""Domain-grouped safe XML migration rewriters."""

import re
from typing import Any
from lxml import etree

from odoo_migrator.domain.finding import Finding
from odoo_migrator.migration_knowledge.versioned_knowledge import get_xml_ref_remaps
from odoo_migrator.rules.registry import RuleDefinition
from ...models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from ..xml_attrs_states import _find_attr_span_in_tag, _find_opening_tag_span


_KNOWN_XML_REF_REMAPS: dict[str, str] = get_xml_ref_remaps(19)


_CORE_MODEL_MODULE_MAP: dict[str, str] = {
    "res.partner": "base",
    "res.users": "base",
    "res.company": "base",
    "product.template": "product",
    "product.product": "product",
    "sale.order": "sale",
    "sale.order.line": "sale",
    "purchase.order": "purchase",
    "purchase.order.line": "purchase",
    "account.move": "account",
    "account.move.line": "account",
    "account.payment": "account",
    "stock.picking": "stock",
    "stock.move": "stock",
    "stock.quant": "stock",
    "mrp.production": "mrp",
    "hr.employee": "hr",
    "crm.lead": "crm",
    "project.project": "project",
    "project.task": "project",
}


def _resolve_binding_model_ref(binding_model: str, target_index: Any) -> str | None:
    """Resolve the defining module for binding_model to build '<module>.model_<slug>'."""
    if target_index is not None:
        try:
            defs = list(target_index.model_providers(binding_model))
            primary = [d for d in defs if not getattr(d, "is_inherit", False) and getattr(d, "location", None)]
            chosen = primary or [d for d in defs if getattr(d, "location", None)]
            if len({d.location.module for d in chosen if d.location.module}) == 1:
                mod = chosen[0].location.module
                return f"{mod}.model_{binding_model.replace('.', '_')}"
        except Exception:
            pass
    mod = _CORE_MODEL_MODULE_MAP.get(binding_model)
    if mod:
        return f"{mod}.model_{binding_model.replace('.', '_')}"
    return None


def generate_xml_record_ref_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remap obsolete XML IDs in ref='...' or groups='...' attributes."""
    lines = original_text.splitlines(keepends=True)
    if finding.start_line < 1 or finding.start_line > len(lines):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"Line {finding.start_line} out of range.",
            finding_id=finding.id,
        )

    target_line = lines[finding.start_line - 1]
    line_start_byte = sum(len(lines[i].encode("utf-8")) for i in range(finding.start_line - 1))
    target_version = int(context.get("target_version", 19))
    xml_ref_remaps = get_xml_ref_remaps(target_version)
    edits: list[SourceEdit] = []

    for old_ref, new_ref in xml_ref_remaps.items():
        if old_ref in target_line:
            idx = 0
            while True:
                pos = target_line.find(old_ref, idx)
                if pos == -1:
                    break
                start_byte = line_start_byte + len(target_line[:pos].encode("utf-8"))
                end_byte = start_byte + len(old_ref.encode("utf-8"))
                edits.append(
                    SourceEdit(
                        start_byte=start_byte,
                        end_byte=end_byte,
                        replacement=new_ref,
                        description=f"Remap XML reference '{old_ref}' to '{new_ref}'",
                    )
                )
                idx = pos + len(old_ref)

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"No matching obsolete XML references found on line {finding.start_line}.",
            finding_id=finding.id,
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("xml_ref_remapped", "strict_xml_parse_succeeds"),
        required_validators=("strict_xml_parse", "rescan_clears_finding"),
    )


def generate_xml_view_id_eval_ref_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Convert broken eval='record_xmlid' on Relational fields (like view_id) to ref='record_xmlid'."""
    lines = original_text.splitlines(keepends=True)
    if finding.start_line < 1 or finding.start_line > len(lines):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"Line {finding.start_line} out of range.",
            finding_id=finding.id,
        )

    target_line = lines[finding.start_line - 1]
    line_start_byte = sum(len(lines[i].encode("utf-8")) for i in range(finding.start_line - 1))

    match = re.search(r'\beval=(["\'])([A-Za-z_]\w*)\1', target_line)
    if not match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Could not locate eval='identifier' on line {finding.start_line}.",
            finding_id=finding.id,
        )

    q = match.group(1)
    ident = match.group(2)
    start_byte = line_start_byte + len(target_line[:match.start()].encode("utf-8"))
    end_byte = line_start_byte + len(target_line[:match.end()].encode("utf-8"))

    edits = [
        SourceEdit(
            start_byte=start_byte,
            end_byte=end_byte,
            replacement=f'ref={q}{ident}{q}',
            description=f"Convert invalid eval='{ident}' to ref='{ident}'",
        )
    ]

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("xml_eval_converted_to_ref", "strict_xml_parse_succeeds"),
        required_validators=("strict_xml_parse", "rescan_clears_finding"),
    )


def generate_xml_unqualified_view_action_ref_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Qualify an action interpolation with the inherited view's module."""
    try:
        root = etree.fromstring(original_text.encode("utf-8"), etree.XMLParser(recover=False))
    except etree.XMLSyntaxError as exc:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.FAILED_VALIDATION,
                         f"XML cannot be parsed: {exc}", finding_id=finding.id)

    parent_module = None
    for node in root.iter("xpath"):
        if node.sourceline != finding.start_line:
            continue
        record = next((ancestor for ancestor in node.iterancestors() if ancestor.tag == "record"), None)
        if record is None:
            continue
        inherit = record.find("field[@name='inherit_id']")
        parent_ref = inherit.get("ref") if inherit is not None else None
        if parent_ref and "." in parent_ref:
            parent_module = parent_ref.split(".", 1)[0]
            break
    if not parent_module:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Could not resolve the inherited view module for the XPath.", finding_id=finding.id)

    lines = original_text.splitlines(keepends=True)
    line_index = finding.start_line - 1
    if not (0 <= line_index < len(lines)):
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_STALE,
                         "Finding line is out of range.", finding_id=finding.id)
    line = lines[line_index]
    token_re = re.compile(r"%\(([A-Za-z_][A-Za-z0-9_]*)\)d")
    matches = list(token_re.finditer(line))
    if not matches:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_ALREADY_FIXED,
                         "No unqualified action interpolation remains on the finding line.", finding_id=finding.id)

    line_start = len("".join(lines[:line_index]).encode("utf-8"))
    edits = tuple(
        SourceEdit(
            line_start + len(line[:match.start(1)].encode("utf-8")),
            line_start + len(line[:match.end(1)].encode("utf-8")),
            f"{parent_module}.{match.group(1)}",
            f"Qualify action XMLID with parent module '{parent_module}'",
        )
        for match in matches
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=edits,
        expected_postconditions=("view_action_xmlid_qualified", "strict_xml_parse_succeeds"),
        required_validators=("strict_xml_parse", "rescan_clears_finding"),
    )


def generate_xml_act_window_target_inline_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remove obsolete <field name="target">inline</field> from ir.actions.act_window records."""
    lines = original_text.splitlines(keepends=True)
    if finding.start_line < 1 or finding.start_line > len(lines):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Finding line out of range.",
            finding_id=finding.id,
        )

    line_start = sum(len(line) for line in lines[:finding.start_line - 1])
    line_text = lines[finding.start_line - 1]
    pattern = re.compile(
        r"^[ \t]*<field\b[^>]*\bname\s*=\s*['\"]target['\"][^>]*>\s*inline\s*</field>[ \t]*\r?\n?"
    )
    match = pattern.match(line_text)
    if not match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot isolate single-line <field name='target'>inline</field> at line {finding.start_line}.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=line_start,
        end_byte=line_start + len(line_text),
        replacement="",
        description="Remove obsolete <field name='target'>inline</field> from ir.actions.act_window",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("act_window_target_inline_removed", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_report_tag_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Convert deprecated <report .../> shortcut tag to <record model='ir.actions.report'>."""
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

    target_report = None
    for elem in root.iter("report"):
        if elem.sourceline == finding.start_line:
            target_report = elem
            break

    if target_report is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <report> element found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    rep_id = (target_report.get("id") or "").strip()
    rep_model = (target_report.get("model") or "").strip()
    rep_string = (target_report.get("string") or "").strip()
    rep_type = (target_report.get("report_type") or "qweb-pdf").strip()
    rep_name = (target_report.get("name") or "").strip()
    rep_file = (target_report.get("file") or rep_name).strip()
    rep_print_name = (target_report.get("print_report_name") or "").strip()
    rep_paperformat = (target_report.get("paperformat") or target_report.get("paperformat_id") or "").strip()

    if not rep_id or not rep_model or not rep_name:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="<report> tag is missing required id, model, or name attribute.",
            finding_id=finding.id,
        )

    tag_span = _find_opening_tag_span(original_text, finding.start_line, "report")
    if tag_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate <report> tag span at line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_start, tag_end = tag_span
    if not original_text[tag_start:tag_end].endswith("/>"):
        close_idx = original_text.find("</report>", tag_end)
        if close_idx != -1:
            tag_end = close_idx + len("</report>")

    # Include leading indentation on the line of tag_start
    line_begin = original_text.rfind("\n", 0, tag_start) + 1
    leading_ws = original_text[line_begin:tag_start]
    indent = leading_ws if leading_ws.strip() == "" else "        "

    from odoo_migrator.migration_knowledge.remaps_v19 import KNOWN_COMODEL_MODULE_MAP
    model_underscored = f"model_{rep_model.replace('.', '_')}"
    core_mod = KNOWN_COMODEL_MODULE_MAP.get(rep_model)
    binding_ref = f"{core_mod}.{model_underscored}" if core_mod else model_underscored

    # Check if a <record id="{rep_id}" model="ir.actions.report"> already exists in this file
    existing_rec = None
    for rec in root.xpath(".//record[@model='ir.actions.report']"):
        if (rec.get("id") or "").strip() == rep_id:
            existing_rec = rec
            break

    if existing_rec is not None:
        edits: list[SourceEdit] = []
        # Remove the duplicate <report .../> element (including trailing newline)
        del_start = line_begin if leading_ws.strip() == "" else tag_start
        del_end = tag_end
        while del_end < len(original_text) and original_text[del_end] in (" ", "\t"):
            del_end += 1
        if del_end < len(original_text) and original_text[del_end] == "\r":
            del_end += 1
        if del_end < len(original_text) and original_text[del_end] == "\n":
            del_end += 1
        edits.append(
            SourceEdit(
                start_byte=del_start,
                end_byte=del_end,
                replacement="",
                description=f"Remove duplicate <report id='{rep_id}'/> tag",
            )
        )

        # Merge missing print_report_name / binding_model_id / binding_type into existing_rec
        existing_fields = {f.get("name") for f in existing_rec.findall("field")}
        extra_lines: list[str] = []
        field_indent = indent + "    "
        if rep_print_name and "print_report_name" not in existing_fields:
            extra_lines.append(f'{field_indent}<field name="print_report_name">{rep_print_name}</field>\n')
        if "binding_model_id" not in existing_fields:
            extra_lines.append(f'{field_indent}<field name="binding_model_id" ref="{binding_ref}"/>\n')
        if "binding_type" not in existing_fields:
            extra_lines.append(f'{field_indent}<field name="binding_type">report</field>\n')

        if extra_lines:
            rec_id_esc = re.escape(rep_id)
            rec_match = re.search(
                rf"<record\b[^>]*\bid=[\"']{rec_id_esc}[\"'][^>]*>.*?(</record>)",
                original_text,
                flags=re.DOTALL,
            )
            if rec_match:
                close_rec_start = rec_match.start(1)
                line_start_close = original_text.rfind("\n", 0, close_rec_start) + 1
                edits.append(
                    SourceEdit(
                        start_byte=line_start_close,
                        end_byte=line_start_close,
                        replacement="".join(extra_lines),
                        description=f"Merge attributes from <report id='{rep_id}'/> into existing ir.actions.report record",
                    )
                )

        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=tuple(edits),
            expected_postconditions=("report_tag_converted_to_record", "strict_xml_parse_succeeds"),
            required_validators=("xml_strict_parse", "rescan_clears_finding"),
        )

    inner_indent = indent + "    "
    rec_lines = [
        f'<record id="{rep_id}" model="ir.actions.report">',
        f'{inner_indent}<field name="name">{rep_string}</field>',
        f'{inner_indent}<field name="model">{rep_model}</field>',
        f'{inner_indent}<field name="report_type">{rep_type}</field>',
        f'{inner_indent}<field name="report_name">{rep_name}</field>',
        f'{inner_indent}<field name="report_file">{rep_file}</field>',
    ]
    if rep_print_name:
        rec_lines.append(f'{inner_indent}<field name="print_report_name">{rep_print_name}</field>')
    if rep_paperformat:
        rec_lines.append(f'{inner_indent}<field name="paperformat_id" ref="{rep_paperformat}"/>')
    rec_lines.append(f'{inner_indent}<field name="binding_model_id" ref="{binding_ref}"/>')
    rec_lines.append(f'{inner_indent}<field name="binding_type">report</field>')
    rec_lines.append(f'{indent}</record>')

    edit = SourceEdit(
        start_byte=tag_start,
        end_byte=tag_end,
        replacement="\n".join(rec_lines),
        description=f"Convert deprecated <report id='{rep_id}'/> tag to <record model='ir.actions.report'>",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("report_tag_converted_to_record", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_act_window_shortcut_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Convert deprecated <act_window .../> XML shortcut tags into <record model='ir.actions.act_window'>."""
    from xml.sax.saxutils import escape as _xml_escape
    from lxml import etree

    target_line = finding.start_line
    pattern = re.compile(r"([ \t]*)(<act_window\b(?:[^>]|\n)*?(?:/>|</act_window>))", re.DOTALL)
    matched: re.Match[str] | None = None
    for m in pattern.finditer(original_text):
        start_line = original_text[:m.start(2)].count("\n") + 1
        end_line = original_text[:m.end(2)].count("\n") + 1
        if start_line <= target_line <= end_line:
            matched = m
            break

    if matched is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No <act_window/> element found at target line.",
            finding_id=finding.id,
        )

    indent = matched.group(1)
    raw_tag = matched.group(2)
    try:
        elem = etree.fromstring(raw_tag.encode("utf-8"))
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Cannot parse <act_window/> element: {exc}",
            finding_id=finding.id,
        )

    attrs = dict(elem.attrib)
    xmlid = attrs.get("id")
    if not xmlid:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="<act_window/> is missing required 'id' attribute.",
            finding_id=finding.id,
        )

    quote_entities = {'"': "&quot;"}
    rec_attrs = [f'id="{_xml_escape(xmlid, quote_entities)}"', 'model="ir.actions.act_window"']
    if attrs.get("groups"):
        rec_attrs.append(f'groups="{_xml_escape(attrs["groups"], quote_entities)}"')

    child_indent = indent + "    "
    field_lines: list[str] = []
    for fname in ("name", "res_model", "view_mode", "target", "domain", "context", "limit"):
        val = attrs.get(fname)
        if val is not None:
            if fname == "view_mode":
                val = ",".join("list" if part.strip() == "tree" else part.strip() for part in val.split(","))
            field_lines.append(f'{child_indent}<field name="{fname}">{_xml_escape(val)}</field>')

    if attrs.get("view_id"):
        vid = _xml_escape(attrs["view_id"], quote_entities)
        field_lines.append(f'{child_indent}<field name="view_id" ref="{vid}"/>')

    binding_model = attrs.get("binding_model") or attrs.get("src_model")
    if binding_model:
        ref_val = _resolve_binding_model_ref(binding_model.strip(), context.get("target_index"))
        if ref_val:
            ref_esc = _xml_escape(ref_val, quote_entities)
            field_lines.append(f'{child_indent}<field name="binding_model_id" ref="{ref_esc}"/>')
        else:
            bm_esc = binding_model.strip().replace("'", "\\'")
            search_expr = f"[('model', '=', '{bm_esc}')]"
            field_lines.append(f'{child_indent}<field name="binding_model_id" search="{_xml_escape(search_expr, quote_entities)}"/>')
        bviews = attrs.get("binding_views")
        if bviews:
            field_lines.append(f'{child_indent}<field name="binding_view_types">{_xml_escape(bviews)}</field>')
        elif attrs.get("multi", "").lower() == "true" or binding_model:
            field_lines.append(f'{child_indent}<field name="binding_view_types">list</field>')

    replacement = f"{indent}<record {' '.join(rec_attrs)}>\n" + "\n".join(field_lines) + f"\n{indent}</record>"
    edit = SourceEdit(
        start_byte=matched.start(),
        end_byte=matched.end(),
        replacement=replacement,
        description=f"Convert deprecated <act_window id='{xmlid}'/> to <record model='ir.actions.act_window'>",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("act_window_shortcut_migrated", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )
