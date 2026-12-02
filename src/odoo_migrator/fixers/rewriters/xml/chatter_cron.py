"""Domain-grouped safe XML migration rewriters."""

import re
from typing import Any
from lxml import etree

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ...models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from ..xml_attrs_states import _find_attr_span_in_tag, _find_opening_tag_span


_STANDARD_CHATTER_FIELDS = {"message_follower_ids", "activity_ids", "message_ids"}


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
