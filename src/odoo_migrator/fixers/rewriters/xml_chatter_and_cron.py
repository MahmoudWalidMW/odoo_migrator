"""Strict, source-preserving rewriters for XML18-VIEW-CHATTER-001, XML19-CRON-NUMBERCALL-001, XML19-SEARCH-GROUP-001, XML19-KANBAN-BOX-001, XML19-VIEW-XPATH-BROKEN-001, and XML19-VIEW-INHERIT-MISSING-001."""

import re
from typing import Any
from lxml import etree

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from .xml_attrs_states import _find_attr_span_in_tag, _find_opening_tag_span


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

_STANDARD_CHATTER_FIELDS = {"message_follower_ids", "activity_ids", "message_ids"}

# Known Odoo 16 -> 19 view XML ID renames
_KNOWN_VIEW_INHERIT_REMAPS: dict[str, str] = {
    "account_asset.view_account_asset_expense_form": "account_asset.view_account_asset_form",
    "hr.res_users_view_form_profile": "hr.res_users_view_form_preferences",
    "hr_contract.hr_contract_view_form": "hr.hr_contract_template_form_view",
    "l10n_gcc_invoice.arabic_english_invoice": "l10n_gcc_invoice.l10n_gcc_report_invoice_document",
}

# Known Odoo 16 -> 19 record ref and group XML ID renames
_KNOWN_XML_REF_REMAPS: dict[str, str] = {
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


def _find_matching_div_end(text: str, open_tag_end: int) -> int | None:
    """Locate the end byte (after '>') of the matching </div> tag starting after open_tag_end."""
    pos = open_tag_end
    length = len(text)
    depth = 1
    while pos < length:
        if text.startswith("<!--", pos):
            end_comment = text.find("-->", pos + 4)
            if end_comment == -1:
                return None
            pos = end_comment + 3
            continue
        if text[pos] in ("'", '"'):
            q = text[pos]
            end_q = text.find(q, pos + 1)
            if end_q == -1:
                return None
            pos = end_q + 1
            continue
        if text.startswith("<div", pos) and text[pos + 4:pos + 5] in (" ", "\t", "\n", "\r", ">", "/"):
            tag_end = text.find(">", pos + 4)
            if tag_end == -1:
                return None
            if text[tag_end - 1] != "/":
                depth += 1
            pos = tag_end + 1
            continue
        if text.startswith("</div", pos) and text[pos + 5:pos + 6] in (" ", "\t", "\n", "\r", ">"):
            tag_end = text.find(">", pos + 5)
            if tag_end == -1:
                return None
            depth -= 1
            if depth == 0:
                return tag_end + 1
            pos = tag_end + 1
            continue
        pos += 1
    return None


def generate_xml_chatter_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace standard <div class="oe_chatter">...</div> block with <chatter/>."""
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

    target_div = None
    for elem in root.iter("div"):
        classes = (elem.get("class") or "").split()
        if "oe_chatter" in classes and elem.sourceline == finding.start_line:
            target_div = elem
            break

    if target_div is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <div class='oe_chatter'> found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    # Ensure div only contains standard chatter <field> children (no custom buttons or widgets)
    for child in target_div:
        if not isinstance(child.tag, str):
            continue
        if child.tag != "field" or child.get("name") not in _STANDARD_CHATTER_FIELDS:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Chatter div contains non-standard child <{child.tag}>; requires manual review.",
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

    line_start = sum(len(line) for line in lines[:finding.start_line - 1])
    line_text = lines[finding.start_line - 1]
    match = re.search(r"<div\b[^>]*\boe_chatter\b[^>]*>", line_text)
    if not match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate opening <div class='oe_chatter'> tag at line {finding.start_line}.",
            finding_id=finding.id,
        )

    div_start = line_start + match.start()
    open_tag_end = line_start + match.end()
    if original_text[open_tag_end - 2:open_tag_end] == "/>":
        div_end = open_tag_end
    else:
        div_end = _find_matching_div_end(original_text, open_tag_end)
        if div_end is None:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Cannot locate matching </div> for chatter container.",
                finding_id=finding.id,
            )

    edit = SourceEdit(
        start_byte=div_start,
        end_byte=div_end,
        replacement="<chatter/>",
        description="Replace <div class='oe_chatter'>...</div> with <chatter/>",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("chatter_div_replaced_with_tag", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_cron_numbercall_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remove <field name="numbercall">...</field> from ir.cron XML records."""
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
    for rec in root.xpath(".//record[@model='ir.cron']"):
        for field in rec.xpath("./field[@name='numbercall']"):
            if field.sourceline == finding.start_line:
                target_field = field
                break
        if target_field is not None:
            break

    if target_field is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <field name='numbercall'> on ir.cron found at line {finding.start_line}.",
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

    line_start = sum(len(line) for line in lines[:finding.start_line - 1])
    line_text = lines[finding.start_line - 1]
    pattern = re.compile(
        r"^[ \t]*<field\b[^>]*\bname\s*=\s*['\"]numbercall['\"][^>]*(?:/>|>[^<]*</field>)[ \t]*\r?\n?"
    )
    match = pattern.match(line_text)
    if not match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot cleanly isolate single-line <field name='numbercall'> at line {finding.start_line}.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=line_start,
        end_byte=line_start + len(line_text),
        replacement="",
        description="Remove deprecated <field name='numbercall'> from ir.cron record",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("cron_numbercall_removed", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_search_group_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remove unsupported expand/string attributes from <group> inside <search> views."""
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

    target_group = None
    for elem in root.iter("group"):
        if (
            elem.sourceline == finding.start_line
            and ("expand" in elem.attrib or "string" in elem.attrib)
            and any(p.tag == "search" for p in elem.iterancestors())
        ):
            target_group = elem
            break

    if target_group is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <group> with expand/string inside <search> found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_span = _find_opening_tag_span(original_text, finding.start_line, "group")
    if tag_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate opening <group> tag at line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_start, tag_end = tag_span
    tag_text = original_text[tag_start:tag_end]
    new_tag = re.sub(
        r"\s+\b(?:expand|string)\s*=\s*(?:\"[^\"]*\"|'[^']*')",
        "",
        tag_text,
        flags=re.DOTALL,
    )
    if new_tag == tag_text:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot locate expand or string attribute in <group> opening tag.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=tag_start,
        end_byte=tag_end,
        replacement=new_tag,
        description="Remove legacy expand/string attributes from <search><group>",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("search_group_attrs_removed", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_kanban_box_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Rename Kanban template t-name='kanban-box' to t-name='card'."""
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

    target_elem = None
    for elem in root.iter():
        if (
            isinstance(elem.tag, str)
            and elem.sourceline == finding.start_line
            and elem.get("t-name") == "kanban-box"
        ):
            target_elem = elem
            break

    if target_elem is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No element with t-name='kanban-box' found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_span = _find_opening_tag_span(original_text, finding.start_line, target_elem.tag, required_attr="t-name")
    if tag_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate opening <{target_elem.tag}> tag at line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_start, tag_end = tag_span
    tag_text = original_text[tag_start:tag_end]
    attr_span = _find_attr_span_in_tag(tag_text, "t-name")
    if attr_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot locate t-name attribute in opening tag.",
            finding_id=finding.id,
        )

    raw_attr = tag_text[attr_span[0]:attr_span[1]]
    quote_char = "'" if "'" in raw_attr and '"' not in raw_attr else '"'
    replacement = f"t-name={quote_char}card{quote_char}"

    edit = SourceEdit(
        start_byte=tag_start + attr_span[0],
        end_byte=tag_start + attr_span[1],
        replacement=replacement,
        description="Rename Kanban template t-name='kanban-box' to t-name='card'",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("kanban_box_renamed_to_card", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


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


def _candidate_xpath_replacements(expr: str, parent_xmlid: str) -> list[tuple[str, str]]:
    """Generate ordered candidate XPath expressions and human-readable reasons."""
    candidates: list[tuple[str, str]] = []

    # 1. Convert /tree or //tree node steps to /list or //list
    expr_list = re.sub(r"(^|/)tree(?=$|/|\[)", r"\1list", expr)
    if expr_list != expr:
        candidates.append((expr_list, "Rename <tree> step to <list> in XPath expression"))

    # 2. stock.view_picking_form: move_ids_without_package was unified into move_ids in Odoo 19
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

    # 3. base.res_config_settings_view_form: //div[hasclass('settings')] -> //form
    if parent_xmlid == "base.res_config_settings_view_form" and expr.strip() in (
        "//div[hasclass('settings')]",
        '//div[hasclass("settings")]',
    ):
        candidates.append((
            "//form",
            "Remap legacy res.config.settings //div[hasclass('settings')] container to //form",
        ))

    # hr_contract's salary container was renamed in the Odoo 19 primary view.
    if parent_xmlid == "hr.hr_contract_template_form_view" and expr in (
        "//group[@name='salary']",
        '//group[@name="salary"]',
    ):
        candidates.append((
            "//group[@name='salary_info']",
            "Remap renamed contract salary group 'salary' to 'salary_info'",
        ))

    # 4. Unprefixed action XML ID inside Same-Module action button (e.g. %(account.action_...)d -> %(action_...)d)
    if "." in parent_xmlid:
        parent_mod = parent_xmlid.split(".")[0]
        prefix_token = f"%({parent_mod}."
        if prefix_token in expr:
            unprefixed = expr.replace(prefix_token, "%(")
            candidates.append((
                unprefixed,
                f"Normalize same-module action button reference in {parent_xmlid}",
            ))

    # 5. Known Odoo 19 standard view field renames (verified against target parent view)
    _VIEW_FIELD_RENAMES = (
        ("ref", "memo", ("account.", "account_")),
        ("group_id", "plan_id", ("analytic.", "analytic_")),
        ("qty_done", "quantity", ("stock.", "stock_")),
        ("quantity_done", "quantity", ""),
        ("product_uom", "product_uom_id", ("purchase.", "purchase_")),
        ("taxes_id", "tax_ids", ("purchase.", "purchase_")),
        ("contract_id", "version_id", ("hr_payroll.", "hr_payroll_")),
    )
    for old_fname, new_fname, view_prefix in _VIEW_FIELD_RENAMES:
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

    # 6. Relax direct child /field[@name=...] to descendant //field[@name=...] when wrapped in a <div> in Odoo 19
    if "/field[@name=" in expr_list and not expr_list.startswith("//field[@name="):
        relaxed_desc = re.sub(r"(?<!/)/field(\[@name=)", r"//field\1", expr_list)
        if relaxed_desc != expr_list:
            candidates.append((
                relaxed_desc,
                f"Relax direct child field selector to descendant selector {relaxed_desc}",
            ))

    # 7. Direct field path fallback when an intermediate layout group/sheet wrapper changed in Odoo 19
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
    verified_expr: str | None = None
    verified_reason: str = ""

    if parent_root is not None:
        parent_tree = etree.ElementTree(parent_root)
        for cand_expr, cand_reason in _candidate_xpath_replacements(expr, parent_xmlid):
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

    if verified_expr is None and record is not None and re.search(r"(^|/)tree(?=$|/|\[)", expr):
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

    old_ref = (target_field.get(attr_name) or "").strip()
    if not old_ref or old_ref not in _KNOWN_VIEW_INHERIT_REMAPS:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Missing parent view '{old_ref}' has no known automatic Odoo 19 view remapping.",
            finding_id=finding.id,
        )

    new_ref = _KNOWN_VIEW_INHERIT_REMAPS[old_ref]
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
    from .py_simple_rewriters import KNOWN_ODOO19_MODEL_RENAMES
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
    if old_model not in KNOWN_ODOO19_MODEL_RENAMES:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Model '{old_model}' has no known replacement in KNOWN_ODOO19_MODEL_RENAMES.",
            finding_id=finding.id,
        )

    new_model = KNOWN_ODOO19_MODEL_RENAMES[old_model]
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
    edits: list[SourceEdit] = []

    for old_ref, new_ref in _KNOWN_XML_REF_REMAPS.items():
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


def generate_xml_res_groups_category_hidden_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Safely remove obsolete category_id='base.module_category_hidden' on res.groups records in Odoo 19."""
    lines = original_text.splitlines(keepends=True)
    target_idx = finding.start_line - 1
    if not (0 <= target_idx < len(lines)):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Line index out of bounds.",
            finding_id=finding.id,
        )

    search_start = max(0, target_idx - 5)
    search_end = min(len(lines), target_idx + 6)
    sub_text = "".join(lines[search_start:search_end])

    field_pattern = re.compile(
        r"^[ \t]*<field\b[^>]*\bname=[\"']category_id[\"'][^>]*\bref=[\"'](?:base\.)?module_category_hidden[\"'][^>]*/>[ \t]*\r?\n?",
        re.MULTILINE,
    )
    m = field_pattern.search(sub_text)
    if not m:
        field_pattern_multi = re.compile(
            r"[ \t]*<field\b[^>]*\bname=[\"']category_id[\"'][^>]*\bref=[\"'](?:base\.)?module_category_hidden[\"'][^>]*>.*?</field>[ \t]*\r?\n?",
            re.DOTALL,
        )
        m = field_pattern_multi.search(sub_text)

    if not m:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Could not match category_id hidden field line in XML.",
            finding_id=finding.id,
        )

    prefix_text = "".join(lines[:search_start])
    start_byte = len(prefix_text.encode("utf-8")) + len(sub_text[:m.start()].encode("utf-8"))
    end_byte = start_byte + len(m.group(0).encode("utf-8"))

    edit = SourceEdit(
        start_byte=start_byte,
        end_byte=end_byte,
        replacement="",
        description="Remove obsolete category_id='base.module_category_hidden' on res.groups in Odoo 19",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("category_id_hidden_removed", "strict_xml_parse_succeeds"),
        required_validators=("strict_xml_parse", "rescan_clears_finding"),
    )


def generate_xml_field_groups_id_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Safely rename groups_id to group_ids in XML technical records in Odoo 19."""
    lines = original_text.splitlines(keepends=True)
    target_idx = finding.start_line - 1
    if not (0 <= target_idx < len(lines)):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Line index out of bounds.",
            finding_id=finding.id,
        )

    search_start = max(0, target_idx - 5)
    search_end = min(len(lines), target_idx + 6)
    sub_text = "".join(lines[search_start:search_end])

    field_pattern = re.compile(
        r"(<field\b[^>]*?\bname=[\"'])groups_id([\"'])",
    )
    m = field_pattern.search(sub_text)
    if not m:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Could not match <field name='groups_id'...> in XML slice.",
            finding_id=finding.id,
        )

    prefix_text = "".join(lines[:search_start])
    start_byte = len(prefix_text.encode("utf-8")) + len(sub_text[:m.start(1)].encode("utf-8")) + len(m.group(1).encode("utf-8"))
    end_byte = start_byte + len("groups_id".encode("utf-8"))

    edit = SourceEdit(
        start_byte=start_byte,
        end_byte=end_byte,
        replacement="group_ids",
        description="Rename groups_id to group_ids in XML technical record for Odoo 19",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("groups_id_renamed_to_group_ids", "strict_xml_parse_succeeds"),
        required_validators=("strict_xml_parse", "rescan_clears_finding"),
    )


def generate_xml_res_groups_users_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Safely rename res.groups.users to res.groups.user_ids in XML data."""
    lines = original_text.splitlines(keepends=True)
    target_idx = finding.start_line - 1
    if not (0 <= target_idx < len(lines)):
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Line index out of bounds.", finding_id=finding.id)

    line = lines[target_idx]
    match = re.search(r"(<field\b[^>]*?\bname=[\"'])users([\"'])", line)
    if not match:
        return FixResult(rule.rule_id, finding.file_path, FixStatus.SKIPPED_AMBIGUOUS,
                         "Could not match <field name='users'...> on the finding line.", finding_id=finding.id)

    start_byte = len("".join(lines[:target_idx]).encode("utf-8")) + len(line[:match.start(0)].encode("utf-8"))
    name_start = start_byte + len(match.group(1).encode("utf-8"))
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(SourceEdit(name_start, name_start + len("users"), "user_ids",
                          "Rename res.groups.users to res.groups.user_ids in Odoo 19"),),
        expected_postconditions=("res_groups_users_renamed_to_user_ids", "strict_xml_parse_succeeds"),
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


def generate_xml_cron_doall_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Remove <field name="doall">...</field> from ir.cron XML records."""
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
    for rec in root.xpath(".//record[@model='ir.cron']"):
        for field in rec.xpath("./field[@name='doall']"):
            if field.sourceline == finding.start_line:
                target_field = field
                break
        if target_field is not None:
            break

    if target_field is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <field name='doall'> on ir.cron found at line {finding.start_line}.",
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

    line_start = sum(len(line) for line in lines[:finding.start_line - 1])
    line_text = lines[finding.start_line - 1]
    pattern = re.compile(
        r"^[ \t]*<field\b[^>]*\bname\s*=\s*['\"]doall['\"][^>]*(?:/>|>[^<]*</field>)[ \t]*\r?\n?"
    )
    match = pattern.match(line_text)
    if not match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot cleanly isolate single-line <field name='doall'> at line {finding.start_line}.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=line_start,
        end_byte=line_start + len(line_text),
        replacement="",
        description="Remove removed <field name='doall'> from ir.cron record",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("cron_doall_removed", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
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


def generate_xml_res_groups_category_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Migrate res.groups <field name='category_id'/> to res.groups.privilege or remove external category_id."""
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
    target_idx = finding.start_line - 1
    if not (0 <= target_idx < len(lines)):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Line index out of bounds.",
            finding_id=finding.id,
        )

    target_field = None
    target_group_rec = None
    for rec in root.xpath(".//record[@model='res.groups']"):
        for fld in rec.xpath("./field[@name='category_id']"):
            if fld.sourceline == finding.start_line:
                target_field = fld
                target_group_rec = rec
                break
        if target_field is not None:
            break

    if target_field is None or target_group_rec is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <field name='category_id'> on res.groups found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    cat_ref = (target_field.get("ref") or target_field.text or "").strip()
    cat_short = cat_ref.split(".")[-1] if cat_ref else ""

    # Check if this category is defined locally in the same file OR shared by multiple groups in the file
    local_cat_rec = None
    for rec in root.xpath(".//record[@model='ir.module.category']"):
        rid = (rec.get("id") or "").strip()
        if rid and (rid == cat_ref or rid == cat_short):
            local_cat_rec = rec
            break

    groups_sharing_cat = 0
    for rec in root.xpath(".//record[@model='res.groups']"):
        for fld in rec.xpath("./field[@name='category_id']"):
            r = (fld.get("ref") or fld.text or "").strip()
            if r == cat_ref and cat_ref:
                groups_sharing_cat += 1

    should_create_privilege = (local_cat_rec is not None) or (groups_sharing_cat >= 2 and bool(cat_short))

    line_start = sum(len(line) for line in lines[:target_idx])
    line_text = lines[target_idx]

    if not should_create_privilege:
        field_pattern = re.compile(
            r"^[ \t]*<field\b[^>]*\bname=[\"']category_id[\"'][^>]*(?:/>|>.*?</field>)[ \t]*\r?\n?"
        )
        m = field_pattern.match(line_text)
        if not m:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Could not isolate <field name='category_id'> line at {finding.start_line}.",
                finding_id=finding.id,
            )
        edit = SourceEdit(
            start_byte=line_start,
            end_byte=line_start + len(line_text),
            replacement="",
            description=f"Remove obsolete category_id='{cat_ref}' from res.groups record in Odoo 19",
        )
        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=(edit,),
            expected_postconditions=("res_groups_category_migrated", "strict_xml_parse_succeeds"),
            required_validators=("xml_strict_parse", "rescan_clears_finding"),
        )

    # Derive privilege XMLID and display name
    mod_name = (finding.metadata or {}).get("module") or ""
    slug = cat_short
    for prefix in ("module_category_human_resources_", "module_category_", "module_", "bi_"):
        if slug.startswith(prefix) and len(slug) > len(prefix):
            slug = slug[len(prefix):]
            break
    if slug.endswith("_category") and len(slug) > len("_category"):
        slug = slug[:-len("_category")]
    if slug == "crm" and mod_name:
        slug = mod_name
    elif slug == "rests" and mod_name:
        slug = mod_name
    priv_id = f"res_groups_privilege_{slug}"

    priv_name = ""
    if local_cat_rec is not None:
        for fld in local_cat_rec.xpath("./field[@name='name']"):
            priv_name = (fld.text or "").strip()
            break
    if not priv_name:
        priv_name = slug.replace("_", " ").title()

    priv_ref = f"{mod_name}.{priv_id}" if (mod_name and "." in cat_ref and not cat_ref.startswith("base.")) else priv_id
    m_indent = re.match(r"^([ \t]*)", line_text)
    field_indent = m_indent.group(1) if m_indent else "        "
    replacement_field_line = f'{field_indent}<field name="privilege_id" ref="{priv_ref}"/>\n'

    edits: list[SourceEdit] = [
        SourceEdit(
            start_byte=line_start,
            end_byte=line_start + len(line_text),
            replacement=replacement_field_line,
            description=f"Replace category_id='{cat_ref}' with privilege_id='{priv_ref}' on res.groups",
        )
    ]

    # Check if privilege record already exists in the file
    existing_priv_rec = next(
        (
            rec
            for rec in root.xpath(".//record[@model='res.groups.privilege']")
            if rec.get("id") in (priv_id, priv_ref)
        ),
        None,
    )
    if target_group_rec.sourceline:
        rec_line_idx = target_group_rec.sourceline - 1
        rec_line_start = sum(len(line) for line in lines[:rec_line_idx])
        rec_indent_match = re.match(r"^([ \t]*)", lines[rec_line_idx])
        rec_indent = rec_indent_match.group(1) if rec_indent_match else "    "
        inner_indent = rec_indent + "    "
        priv_block = (
            f'{rec_indent}<record model="res.groups.privilege" id="{priv_id}">\n'
            f'{inner_indent}<field name="name">{priv_name}</field>\n'
            f'{inner_indent}<field name="category_id" ref="{cat_ref}"/>\n'
            f'{rec_indent}</record>\n\n'
        )
        if existing_priv_rec is None:
            edits.append(
                SourceEdit(
                    start_byte=rec_line_start,
                    end_byte=rec_line_start,
                    replacement=priv_block,
                    description=f"Insert res.groups.privilege record '{priv_id}' for category '{cat_ref}'",
                )
            )
        elif existing_priv_rec.sourceline and existing_priv_rec.sourceline > target_group_rec.sourceline:
            # Move existing privilege record above this earlier res.groups record.
            priv_start_idx = existing_priv_rec.sourceline - 1
            priv_end_idx = priv_start_idx
            while priv_end_idx < len(lines) and "</record>" not in lines[priv_end_idx]:
                priv_end_idx += 1
            if priv_end_idx < len(lines):
                priv_end_idx += 1
                if priv_end_idx < len(lines) and not lines[priv_end_idx].strip():
                    priv_end_idx += 1
                priv_char_start = sum(len(line) for line in lines[:priv_start_idx])
                priv_char_end = sum(len(line) for line in lines[:priv_end_idx])
                edits.append(
                    SourceEdit(
                        start_byte=rec_line_start,
                        end_byte=rec_line_start,
                        replacement=priv_block,
                        description=f"Move res.groups.privilege record '{priv_id}' before first res.groups consumer",
                    )
                )
                edits.append(
                    SourceEdit(
                        start_byte=priv_char_start,
                        end_byte=priv_char_end,
                        replacement="",
                        description=f"Remove later duplicate position of res.groups.privilege record '{priv_id}'",
                    )
                )

    edits.sort(key=lambda e: e.start_byte)

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("res_groups_category_migrated", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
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

    edit = SourceEdit(
        start_byte=start_byte,
        end_byte=end_byte,
        replacement=replacement_arch,
        description=f"Modernize res.config.settings view '{rec_id}' to Odoo 19 <block>/<setting> tags",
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




