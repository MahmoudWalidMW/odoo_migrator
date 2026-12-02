"""Domain-grouped safe XML migration rewriters."""

import re
from typing import Any
from lxml import etree

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ...models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest
from ..xml_attrs_states import _find_attr_span_in_tag, _find_opening_tag_span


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
