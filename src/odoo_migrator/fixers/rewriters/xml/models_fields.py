"""Domain-grouped safe XML migration rewriters."""

import re
from typing import Any
from lxml import etree

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ...models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from ..xml_attrs_states import _find_attr_span_in_tag, _find_opening_tag_span


def generate_xml_stock_valuation_layer_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Safely neutralize XML <record> targeting or inheriting removed stock.valuation.layer."""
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

    target_record = None
    for elem in root.iter("record"):
        if elem.sourceline == finding.start_line or (
            finding.start_line and abs(elem.sourceline - finding.start_line) <= 5
        ):
            target_record = elem
            break

    if target_record is None:
        for elem in root.iter("record"):
            is_match = False
            for fld in elem.findall("field"):
                if fld.get("name") == "model" and (fld.text or "").strip() == "stock.valuation.layer":
                    is_match = True
                elif fld.get("name") == "inherit_id" and "stock_valuation_layer" in (fld.get("ref") or fld.text or ""):
                    is_match = True
            if is_match:
                target_record = elem
                break

    if target_record is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <record> element found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    rec_id = target_record.get("id") or ""
    escaped_id = re.escape(rec_id)
    rec_pattern = re.compile(
        rf"([ \t]*<record\b[^>]*\bid=[\"']{escaped_id}[\"'][^>]*>.*?</record>)",
        re.DOTALL,
    )
    match = rec_pattern.search(original_text)
    if not match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Could not locate byte span of <record id='{rec_id}'>.",
            finding_id=finding.id,
        )

    start_byte, end_byte = match.span()
    orig_block = match.group(1)
    safe_block = orig_block.replace("--", "- -")
    replacement = (
        f"<!-- ======================================================================= -->\n"
        f"<!-- [CRITICAL MANUAL ACTION REQUIRED - HIGH PRIORITY]                      -->\n"
        f"<!-- Model 'stock.valuation.layer' was removed in Odoo 19.                   -->\n"
        f"<!-- This view was temporarily neutralized to allow server startup.          -->\n"
        f"<!-- Migrate any custom fields to 'stock.move' views, then delete this block.-->\n"
        f"<!-- ======================================================================= -->\n"
        f"<!--\n"
        f"{safe_block}\n"
        f"-->"
    )

    edit = SourceEdit(
        start_byte=start_byte,
        end_byte=end_byte,
        replacement=replacement,
        description=f"[CRITICAL MANUAL ACTION REQUIRED] Neutralized stock.valuation.layer view <record id='{rec_id}'> to unblock startup. Fields must be migrated to stock.move views.",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("xml_record_neutralized", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_view_model_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remap renamed model in <field name='model'>old_model</field>."""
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
    from odoo_migrator.migration_knowledge.versioned_knowledge import get_model_renames
    target_version = int(context.get("target_version", 19))
    model_renames = get_model_renames(target_version)
    match = re.search(r'(<field\b[^>]*name=["\']model["\'][^>]*>\s*)([^<\s]+)(\s*</field>)', target_line)
    if not match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot match <field name='model'> on line {finding.start_line}.",
            finding_id=finding.id,
        )

    old_model = match.group(2).strip()
    if old_model not in model_renames:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Model '{old_model}' has no known replacement for Odoo {target_version}.",
            finding_id=finding.id,
        )

    new_model = model_renames[old_model]
    line_start_byte = sum(len(lines[i].encode("utf-8")) for i in range(finding.start_line - 1))
    prefix_bytes = target_line[:match.start(2)].encode("utf-8")
    val_bytes = match.group(2).encode("utf-8")
    start_byte = line_start_byte + len(prefix_bytes)
    end_byte = start_byte + len(val_bytes)

    edit = SourceEdit(
        start_byte=start_byte,
        end_byte=end_byte,
        replacement=new_model,
        description=f"Remap view model '{old_model}' to '{new_model}'",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("view_model_remapped", "strict_xml_parse_succeeds"),
        required_validators=("strict_xml_parse", "rescan_clears_finding"),
    )


def generate_xml_uom_category_field_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remove obsolete <field name='product_uom_category_id'/> or strip domain='[(\"category_id\", ...)]'."""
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

    lines = original_text.splitlines(keepends=True)
    if finding.start_line > len(lines):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Finding line exceeds file length.",
            finding_id=finding.id,
        )

    target_field = None
    for field in root.xpath(".//field"):
        if field.sourceline == finding.start_line:
            target_field = field
            break

    if target_field is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <field> found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    field_name = target_field.get("name") or ""
    domain_val = target_field.get("domain") or ""

    # Case 1: <field name="product_uom_category_id" .../>
    if field_name == "product_uom_category_id":
        line_idx = finding.start_line - 1
        line_text = lines[line_idx]
        pattern = re.compile(
            r"^[ \t]*<field\b[^>]*\bname\s*=\s*['\"]product_uom_category_id['\"][^>]*(?:/>|>[^<]*</field>)[ \t]*\r?\n?"
        )
        m = pattern.search(line_text)
        if m:
            start_char = sum(len(line) for line in lines[:line_idx]) + m.start()
            end_char = sum(len(line) for line in lines[:line_idx]) + m.end()
            edit = SourceEdit(
                start_byte=start_char,
                end_byte=end_char,
                replacement="",
                description="Remove obsolete <field name='product_uom_category_id'/> element",
            )
            return PatchPlan(
                finding_id=finding.id,
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                source_digest=compute_source_digest(original_text),
                edits=(edit,),
                expected_postconditions=("product_uom_category_id_field_removed",),
                required_validators=("strict_xml_parse", "rescan_clears_finding"),
            )
        else:
            # Handle multi-line <field ... /> tags
            start_idx = line_idx
            while start_idx >= 0 and "<field" not in lines[start_idx]:
                start_idx -= 1
            if start_idx >= 0 and "product_uom_category_id" in "".join(lines[start_idx : line_idx + 1]):
                start_char = sum(len(line) for line in lines[:start_idx])
                end_char = sum(len(line) for line in lines[: line_idx + 1])
                edit = SourceEdit(
                    start_byte=start_char,
                    end_byte=end_char,
                    replacement="",
                    description="Remove obsolete multi-line <field name='product_uom_category_id'/> element",
                )
                return PatchPlan(
                    finding_id=finding.id,
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    source_digest=compute_source_digest(original_text),
                    edits=(edit,),
                    expected_postconditions=("product_uom_category_id_field_removed",),
                    required_validators=("strict_xml_parse", "rescan_clears_finding"),
                )

    # Case 2: domain="[('category_id', ...)]" on a field tag
    if "category_id" in domain_val:
        tag_span = _find_opening_tag_span(original_text, finding.start_line, "field")
        if tag_span is not None:
            tag_open, tag_close = tag_span
            tag_text = original_text[tag_open:tag_close]
            attr_slice = _find_attr_span_in_tag(tag_text, "domain")
            if attr_slice is not None:
                a_start, a_end = attr_slice
                prefix = tag_text[:a_start]
                m_ws = re.search(r"[ \t]+$", prefix)
                start_byte = tag_open + (m_ws.start() if m_ws else a_start)
                end_byte = tag_open + a_end
                edit = SourceEdit(
                    start_byte=start_byte,
                    end_byte=end_byte,
                    replacement="",
                    description="Remove obsolete domain attribute referencing category_id",
                )
                return PatchPlan(
                    finding_id=finding.id,
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    source_digest=compute_source_digest(original_text),
                    edits=(edit,),
                    expected_postconditions=("category_id_domain_removed",),
                    required_validators=("strict_xml_parse", "rescan_clears_finding"),
                )

    return FixResult(
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        status=FixStatus.SKIPPED_AMBIGUOUS,
        reason=f"Unable to safely locate target slice in <field> at line {finding.start_line}.",
        finding_id=finding.id,
    )


def generate_xml_view_field_rename_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Rename or remove obsolete core fields (product_uom, taxes_id, quantity_done, scrapped) in XML views/subviews."""
    action = (finding.target_context or {}).get("action") or "rename"
    old_field = (finding.target_context or {}).get("old_field") or ""
    new_field = (finding.target_context or {}).get("target_field") or ""
    lines = original_text.splitlines(keepends=True)

    if finding.start_line < 1 or finding.start_line > len(lines):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Finding line out of range.",
            finding_id=finding.id,
        )

    if action == "remove_field":
        line_idx = finding.start_line - 1
        line_start = sum(len(line) for line in lines[:line_idx])
        line_text = lines[line_idx]
        pattern = re.compile(
            rf"^[ \t]*<field\b[^>]*\bname\s*=\s*['\"]{re.escape(old_field)}['\"][^>]*(?:/>|>[^<]*</field>)[ \t]*\r?\n?"
        )
        if pattern.match(line_text):
            edit = SourceEdit(
                start_byte=line_start,
                end_byte=line_start + len(line_text),
                replacement="",
                description=f"Remove removed Odoo 19 field <field name='{old_field}'/> from view",
            )
            return PatchPlan(
                finding_id=finding.id,
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                source_digest=compute_source_digest(original_text),
                edits=(edit,),
                expected_postconditions=("xml_view_field_updated", "strict_xml_parse_succeeds"),
                required_validators=("xml_strict_parse", "rescan_clears_finding"),
            )

    if action == "remove_decoration":
        tag_name = (finding.target_context or {}).get("tag") or "list"
        tag_span = _find_opening_tag_span(original_text, finding.start_line, tag_name)
        if tag_span is None:
            tag_span = _find_opening_tag_span(original_text, finding.start_line, "tree" if tag_name == "list" else "list")
        if tag_span is not None:
            tag_start, tag_end = tag_span
            tag_text = original_text[tag_start:tag_end]
            new_tag = re.sub(
                r"\s+\bdecoration-[a-z]+\s*=\s*(?:\"[^\"]*\bscrapped\b[^\"]*\"|'[^']*\bscrapped\b[^']*')",
                "",
                tag_text,
            )
            if new_tag != tag_text:
                edit = SourceEdit(
                    start_byte=tag_start,
                    end_byte=tag_end,
                    replacement=new_tag,
                    description="Remove decoration attribute referencing removed field 'scrapped' on stock.move",
                )
                return PatchPlan(
                    finding_id=finding.id,
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    source_digest=compute_source_digest(original_text),
                    edits=(edit,),
                    expected_postconditions=("xml_view_field_updated", "strict_xml_parse_succeeds"),
                    required_validators=("xml_strict_parse", "rescan_clears_finding"),
                )

    if action == "rename_filter_domain" and old_field and new_field:
        tag_span = _find_opening_tag_span(original_text, finding.start_line, "field", required_attr="filter_domain")
        if tag_span is not None:
            tag_start, tag_end = tag_span
            tag_text = original_text[tag_start:tag_end]
            attr_span = _find_attr_span_in_tag(tag_text, "filter_domain")
            if attr_span is not None:
                raw_attr = tag_text[attr_span[0]:attr_span[1]]
                new_attr = re.sub(
                    rf"(\(\s*)(['\"]){re.escape(old_field)}\2(\s*,)",
                    rf"\1\2{new_field}\2\3",
                    raw_attr,
                )
                if new_attr != raw_attr:
                    edit = SourceEdit(
                        start_byte=tag_start + attr_span[0],
                        end_byte=tag_start + attr_span[1],
                        replacement=new_attr,
                        description=f"Rename filter_domain field '{old_field}' to '{new_field}'",
                    )
                    return PatchPlan(
                        finding_id=finding.id,
                        rule_id=rule.rule_id,
                        file_path=finding.file_path,
                        source_digest=compute_source_digest(original_text),
                        edits=(edit,),
                        expected_postconditions=("xml_view_field_updated", "strict_xml_parse_succeeds"),
                        required_validators=("xml_strict_parse", "rescan_clears_finding"),
                    )

    if action == "rename" and old_field and new_field:
        tag_span = _find_opening_tag_span(original_text, finding.start_line, "field", required_attr="name")
        if tag_span is not None:
            tag_start, tag_end = tag_span
            tag_text = original_text[tag_start:tag_end]
            attr_span = _find_attr_span_in_tag(tag_text, "name")
            if attr_span is not None:
                raw_attr = tag_text[attr_span[0]:attr_span[1]]
                quote_char = "'" if "'" in raw_attr and '"' not in raw_attr else '"'
                replacement = f"name={quote_char}{new_field}{quote_char}"
                edit = SourceEdit(
                    start_byte=tag_start + attr_span[0],
                    end_byte=tag_start + attr_span[1],
                    replacement=replacement,
                    description=f"Rename view field '{old_field}' to '{new_field}'",
                )
                return PatchPlan(
                    finding_id=finding.id,
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    source_digest=compute_source_digest(original_text),
                    edits=(edit,),
                    expected_postconditions=("xml_view_field_updated", "strict_xml_parse_succeeds"),
                    required_validators=("xml_strict_parse", "rescan_clears_finding"),
                )

    return FixResult(
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        status=FixStatus.SKIPPED_AMBIGUOUS,
        reason=f"Cannot safely locate target XML view field at line {finding.start_line}.",
        finding_id=finding.id,
    )


def generate_xml_product_type_storable_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace ('type', '=', 'product') with ('is_storable', '=', True) in XML field domains."""
    lines = original_text.splitlines(keepends=True)
    start_line = max(1, finding.start_line)
    end_line = max(start_line, finding.end_line)
    start_b = sum(len(lines[i]) for i in range(min(start_line - 1, len(lines))))
    end_b = sum(len(lines[i]) for i in range(min(end_line, len(lines))))
    slice_text = original_text[start_b:end_b]

    target_ctx = finding.target_context or {}
    field_name = target_ctx.get("field_name") or ""
    comodel = target_ctx.get("comodel")
    name_pat = re.escape(str(field_name)) if field_name else r"[^\s\"']+"
    tag_re = re.compile(
        rf"<field\b[^>]*?\bname=[\"']{name_pat}[\"'][^>]*?\bdomain=([\"'])([\s\S]*?)\1[^>]*?>",
        re.DOTALL,
    )
    m = tag_re.search(slice_text)
    if not m:
        # Also support domain before name attribute
        tag_re2 = re.compile(
            rf"<field\b[^>]*?\bdomain=([\"'])([\s\S]*?)\1[^>]*?\bname=[\"']{name_pat}[\"'][^>]*?>",
            re.DOTALL,
        )
        m = tag_re2.search(slice_text)
    if not m:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Could not match <field domain='...'> in XML slice.",
            finding_id=finding.id,
        )

    dom_val = m.group(2)
    allowed_fields = r"(?:product_id\.|product_tmpl_id\.)?"
    if comodel in {"product.product", "product.template"}:
        leaf_re = re.compile(
            rf"\(\s*(['\"])({allowed_fields})type\1\s*,\s*(['\"])(=|!=)\3\s*,\s*(['\"])product\5\s*\)"
        )
    else:
        leaf_re = re.compile(
            r"\(\s*(['\"])(product_id\.|product_tmpl_id\.)type\1\s*,\s*(['\"])(=|!=)\3\s*,\s*(['\"])product\5\s*\)"
        )

    new_dom_val = leaf_re.sub(
        lambda lm: f"({lm.group(1)}{lm.group(2)}is_storable{lm.group(1)}, {lm.group(3)}={lm.group(3)}, {'True' if lm.group(4) == '=' else 'False'})",
        dom_val,
    )
    if new_dom_val == dom_val:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No product type=='product' leaf found in XML domain attribute.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=start_b + m.start(2),
        end_byte=start_b + m.end(2),
        replacement=new_dom_val,
        description="Replace ('type', '=', 'product') with ('is_storable', '=', True) in XML field domain",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("xml_product_type_migrated_to_is_storable", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_qweb_partner_mobile_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace 'partner_id.mobile' (and partner_shipping/invoice_id.mobile) with '.phone' in QWeb attributes."""
    target_ctx = finding.target_context or {}
    attr_name = target_ctx.get("attr") or ""
    if not attr_name:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Missing QWeb attribute name in target_context.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    if finding.start_line < 1 or finding.start_line > len(lines):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Finding line out of range.",
            finding_id=finding.id,
        )

    line_start = sum(len(line) for line in lines[: finding.start_line - 1])
    tag_end = original_text.find(">", line_start)
    if tag_end == -1:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Could not locate closing '>' of QWeb tag.",
            finding_id=finding.id,
        )

    tag_text = original_text[line_start : tag_end + 1]
    attr_re = re.compile(rf"(\b{re.escape(attr_name)}\s*=\s*([\"']))(.*?)(\2)", re.DOTALL)
    m = attr_re.search(tag_text)
    if not m:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"Attribute '{attr_name}' not found on QWeb tag.",
            finding_id=finding.id,
        )

    old_val = m.group(3)
    new_val = re.sub(r"\b(partner_id|partner_shipping_id|partner_invoice_id)\.mobile\b", r"\1.phone", old_val)
    if new_val == old_val:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No partner_id.mobile reference found in QWeb attribute value.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=line_start + m.start(3),
        end_byte=line_start + m.end(3),
        replacement=new_val,
        description=f"Replace 'partner_id.mobile' with 'partner_id.phone' in QWeb '{attr_name}'",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("qweb_partner_mobile_renamed_to_phone", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_account_company_ids_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace 'company_id' with 'company_ids' inside XML <field domain='...'> on account.account."""
    target_ctx = finding.target_context or {}
    paths = tuple(target_ctx.get("paths") or ("company_id",))
    expected_field = str(target_ctx.get("field_name") or "")

    span = _find_opening_tag_span(original_text, finding.start_line, "field", required_attr="domain")
    if span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Could not locate opening <field> tag with domain attribute.",
            finding_id=finding.id,
        )

    tag_start, tag_end = span
    tag_text = original_text[tag_start:tag_end]
    if expected_field:
        name_span = _find_attr_span_in_tag(tag_text, "name")
        if name_span:
            name_m = re.match(r"^name\s*=\s*([\"'])(.*)\1$", tag_text[name_span[0] : name_span[1]], re.DOTALL)
            if name_m and name_m.group(2) != expected_field:
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_STALE,
                    reason=f"Field name mismatch on <field> tag (expected '{expected_field}').",
                    finding_id=finding.id,
                )

    domain_span = _find_attr_span_in_tag(tag_text, "domain")
    if domain_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Attribute 'domain' not found on <field> tag.",
            finding_id=finding.id,
        )

    attr_start, attr_end = domain_span
    domain_match = re.match(r"^(domain\s*=\s*([\"']))(.*)(\2)$", tag_text[attr_start:attr_end], re.DOTALL)
    if domain_match is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Could not parse 'domain' attribute value on <field> tag.",
            finding_id=finding.id,
        )

    val_start = attr_start + domain_match.start(3)
    val_end = attr_start + domain_match.end(3)
    old_domain = domain_match.group(3)
    new_domain = old_domain

    for p in paths:
        if p == "company_id":
            new_domain = re.sub(
                r"(\(\s*(['\"]))company_id(\2\s*,)",
                r"\1company_ids\3",
                new_domain,
            )
        elif p.endswith(".company_id"):
            prefix = re.escape(p[: -len(".company_id")])
            new_domain = re.sub(
                rf"(\(\s*(['\"]){prefix}\.)company_id(\2\s*,)",
                r"\1company_ids\3",
                new_domain,
            )

    if new_domain == old_domain:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching company_id domain leaf found to migrate.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=tag_start + val_start,
        end_byte=tag_start + val_end,
        replacement=new_domain,
        description="Migrate XML field domain 'company_id' to 'company_ids' for account.account",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("strict_xml_parse_succeeds",),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_view_context_active_id_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace bare 'active_id' value with 'id' inside view context='...' attribute."""
    tag_name = (finding.target_context or {}).get("tag") or "button"
    tag_span = _find_opening_tag_span(original_text, finding.start_line, tag_name, required_attr="context")
    if tag_span is None and tag_name != "field":
        tag_span = _find_opening_tag_span(original_text, finding.start_line, "field", required_attr="context")
    if tag_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No tag with context attribute found on line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_start, tag_end = tag_span
    tag_text = original_text[tag_start:tag_end]
    attr_span = _find_attr_span_in_tag(tag_text, "context")
    if attr_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Could not locate context attribute span.",
            finding_id=finding.id,
        )

    val_start, val_end = attr_span
    old_ctx = tag_text[val_start:val_end]
    new_ctx = re.sub(r"(?<!['\"])\bactive_id\b(?!['\"\s]*:)", "id", old_ctx)
    if new_ctx == old_ctx:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No bare 'active_id' found in context attribute.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=tag_start + val_start,
        end_byte=tag_start + val_end,
        replacement=new_ctx,
        description="Replace bare 'active_id' with 'id' in view context expression",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("strict_xml_parse_succeeds",),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def _rewrite_deprecated_domain_str(domain_str: str, paths: tuple[str, ...]) -> str:
    """Invert ('deprecated', '='|'!=', True|False) leaves to ('active', '=', False|True)."""
    updated = domain_str
    for p in paths:
        prefix = re.escape(p[: -len(".deprecated")] + ".") if p.endswith(".deprecated") else ""
        active_field = f"{p[: -len('.deprecated')]}.active" if p.endswith(".deprecated") else "active"
        pattern = re.compile(rf"\(\s*(['\"]){prefix}deprecated\1\s*,\s*(['\"])(=|!=)\2\s*,\s*(True|False)\s*\)")

        def _repl(m: re.Match[str], af: str = active_field) -> str:
            q1, op_q, op, val_str = m.group(1), m.group(2), m.group(3), m.group(4)
            is_true = val_str == "True"
            new_bool = (not is_true) if op == "=" else is_true
            return f"({q1}{af}{q1}, {op_q}={op_q}, {new_bool})"

        updated = pattern.sub(_repl, updated)
    return updated


def generate_xml_account_deprecated_domain_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace ('deprecated', '=', False/True) with ('active', '=', True/False) inside XML field domain."""
    target_ctx = finding.target_context or {}
    paths = tuple(target_ctx.get("paths") or ("deprecated",))
    expected_field = str(target_ctx.get("field_name") or "")

    span = _find_opening_tag_span(original_text, finding.start_line, "field", required_attr="domain")
    if span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Could not locate opening <field> tag with domain attribute.",
            finding_id=finding.id,
        )

    tag_start, tag_end = span
    tag_text = original_text[tag_start:tag_end]
    if expected_field:
        name_span = _find_attr_span_in_tag(tag_text, "name")
        if name_span:
            name_m = re.match(r"^name\s*=\s*([\"'])(.*)\1$", tag_text[name_span[0] : name_span[1]], re.DOTALL)
            if name_m and name_m.group(2) != expected_field:
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_STALE,
                    reason=f"Field name mismatch on <field> tag (expected '{expected_field}').",
                    finding_id=finding.id,
                )

    domain_span = _find_attr_span_in_tag(tag_text, "domain")
    if domain_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Attribute 'domain' not found on <field> tag.",
            finding_id=finding.id,
        )

    attr_start, attr_end = domain_span
    domain_match = re.match(r"^(domain\s*=\s*([\"']))(.*)(\2)$", tag_text[attr_start:attr_end], re.DOTALL)
    if domain_match is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Could not parse 'domain' attribute value on <field> tag.",
            finding_id=finding.id,
        )

    val_start = attr_start + domain_match.start(3)
    val_end = attr_start + domain_match.end(3)
    old_domain = domain_match.group(3)
    new_domain = _rewrite_deprecated_domain_str(old_domain, paths)

    if new_domain == old_domain:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No matching deprecated boolean domain leaf found to migrate.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=tag_start + val_start,
        end_byte=tag_start + val_end,
        replacement=new_domain,
        description="Migrate XML field domain 'deprecated' to inverted 'active' for account.account",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("strict_xml_parse_succeeds",),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_view_context_active_id_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace bare 'active_id' value with 'id' inside view context='...' attribute."""
    tag_name = (finding.target_context or {}).get("tag") or "button"
    tag_span = _find_opening_tag_span(original_text, finding.start_line, tag_name, required_attr="context")
    if tag_span is None and tag_name != "field":
        tag_span = _find_opening_tag_span(original_text, finding.start_line, "field", required_attr="context")
    if tag_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No tag with context attribute found on line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_start, tag_end = tag_span
    tag_text = original_text[tag_start:tag_end]
    attr_span = _find_attr_span_in_tag(tag_text, "context")
    if attr_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Could not locate context attribute span.",
            finding_id=finding.id,
        )

    val_start, val_end = attr_span
    old_ctx = tag_text[val_start:val_end]
    new_ctx = re.sub(r"(?<!['\"])\bactive_id\b(?!['\"\s]*:)", "id", old_ctx)
    if new_ctx == old_ctx:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="No bare 'active_id' found in context attribute.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=tag_start + val_start,
        end_byte=tag_start + val_end,
        replacement=new_ctx,
        description="Replace bare 'active_id' with 'id' in view context expression",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("strict_xml_parse_succeeds",),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )
