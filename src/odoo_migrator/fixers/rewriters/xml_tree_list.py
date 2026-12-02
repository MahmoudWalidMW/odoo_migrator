"""Strict, source-preserving rewriter for XML18-VIEW-TREE-LIST-001."""

import re
from typing import Any
from lxml import etree

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest


def _is_view_architecture_record(record_elem: Any) -> bool:
    """Check if an lxml Element is an ir.ui.view record."""
    if record_elem.tag != "record":
        return False
    model = record_elem.get("model")
    if model == "ir.ui.view":
        return True
    for child in record_elem:
        if child.tag == "field" and child.get("name") == "arch" and child.get("type") == "xml":
            return True
    return False


def _find_eligible_tree_nodes(root: Any) -> list[Any]:
    """Find <tree> elements that structurally belong to an Odoo view architecture."""
    eligible = []
    # Case 1: Direct view root <tree> or <tree> inside <record>
    for elem in root.iter():
        if elem.tag == "tree":
            # Walk up to verify it is inside a view arch
            parent = elem.getparent()
            inside_arch = False
            while parent is not None:
                if parent.tag == "field" and parent.get("name") == "arch":
                    rec = parent.getparent()
                    if rec is not None and _is_view_architecture_record(rec):
                        inside_arch = True
                        break
                elif parent.tag == "record" and _is_view_architecture_record(parent):
                    inside_arch = True
                    break
                parent = parent.getparent()

            # Also allow root-level <tree> in pure view files (e.g. standard Odoo arch files)
            if inside_arch or elem == root:
                eligible.append(elem)
    return eligible


def _find_matching_close_tag(text: str, start_pos: int) -> int | None:
    """
    Find the offset of the matching </tree> tag starting after start_pos.
    Properly handles tag depth, skipping comments (<!-- -->) and quotes.
    Returns the character offset of '</tree>' or None if not found.
    """
    pos = start_pos
    length = len(text)
    depth = 1

    while pos < length:
        # Skip XML comments
        if text.startswith("<!--", pos):
            end_comment = text.find("-->", pos + 4)
            if end_comment == -1:
                return None
            pos = end_comment + 3
            continue

        # Skip CDATA
        if text.startswith("<![CDATA[", pos):
            end_cdata = text.find("]]>", pos + 9)
            if end_cdata == -1:
                return None
            pos = end_cdata + 3
            continue

        # Skip XML tags cleanly (skipping quoted strings ONLY inside <...>)
        if text[pos] == "<":
            if text.startswith("<tree", pos):
                next_char = text[pos + 5:pos + 6]
                if next_char in (" ", "\t", "\n", "\r", ">", "/"):
                    # Find tag end to see if it's self-closing
                    tag_end = pos + 5
                    is_self_close = False
                    while tag_end < length and text[tag_end] != ">":
                        if text[tag_end] in ('"', "'"):
                            q = text[tag_end]
                            end_q = text.find(q, tag_end + 1)
                            if end_q == -1:
                                break
                            tag_end = end_q + 1
                        else:
                            if text[tag_end] == "/" and tag_end + 1 < length and text[tag_end + 1] == ">":
                                is_self_close = True
                            tag_end += 1
                    if not is_self_close:
                        depth += 1
                    pos = tag_end + 1
                    continue

            if text.startswith("</tree", pos):
                next_char = text[pos + 6:pos + 7]
                if next_char in (">", " ", "\t", "\n", "\r"):
                    depth -= 1
                    if depth == 0:
                        return pos
                    # Advance past this closing tag
                    end_close = text.find(">", pos)
                    if end_close == -1:
                        return None
                    pos = end_close + 1
                    continue

            # Advance past any other <...> tag, respecting quoted attributes
            tag_end = pos + 1
            while tag_end < length and text[tag_end] != ">":
                if text[tag_end] in ('"', "'"):
                    q = text[tag_end]
                    end_q = text.find(q, tag_end + 1)
                    if end_q == -1:
                        return None
                    tag_end = end_q + 1
                else:
                    tag_end += 1
            pos = tag_end + 1
            continue

        pos += 1

    return None


def generate_xml_tree_list_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """
    Generate a precise, source-preserving PatchPlan renaming <tree> to <list>.
    Leaves all whitespace, comments, attribute formatting, and XML declarations intact.
    """
    # Step 1: Strict parse to prove XML validity
    try:
        parser = etree.XMLParser(recover=False, remove_blank_text=False)
        root = etree.fromstring(original_text.encode("utf-8"), parser=parser)
    except Exception as e:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Source XML is malformed and cannot be safely transformed: {e}",
            finding_id=finding.id,
        )

    # Step 2: Locate structurally eligible tree nodes
    eligible_nodes = _find_eligible_tree_nodes(root)
    if not eligible_nodes:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason="No eligible <tree> view architecture elements found; file may already be migrated.",
            finding_id=finding.id,
        )

    # Step 3: Match the node corresponding to the finding
    target_node = None
    target_line = finding.start_line

    if target_line:
        for node in eligible_nodes:
            if node.sourceline == target_line:
                target_node = node
                break
    elif len(eligible_nodes) == 1:
        target_node = eligible_nodes[0]
        target_line = target_node.sourceline

    if target_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"Target <tree> node at line {finding.start_line} was not found; finding is stale.",
            finding_id=finding.id,
        )

    # Step 4: Locate character offsets in source text preserving original formatting
    lines = original_text.splitlines(keepends=True)
    if target_line > len(lines):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"Line {target_line} exceeds file line count {len(lines)}.",
            finding_id=finding.id,
        )

    # Calculate byte offset to the start of target_line
    line_start_offset = sum(len(line) for line in lines[:target_line - 1])
    line_content = lines[target_line - 1]

    # Look for opening <tree on or starting at target_line (or spanning into target_line)
    pattern = re.compile(r"<tree(?=[\s>/])")
    match = pattern.search(line_content)
    if match:
        open_tag_start = line_start_offset + match.start()
    else:
        candidates: list[int] = []
        length = len(original_text)
        for m in pattern.finditer(original_text):
            o_start = m.start()
            pfx = original_text[:o_start]
            if pfx.count("<!--") > pfx.count("-->"):
                continue
            pos = o_start + 5
            end_off = None
            while pos < length:
                ch = original_text[pos]
                if ch in ("'", '"'):
                    end_q = original_text.find(ch, pos + 1)
                    if end_q == -1:
                        break
                    pos = end_q + 1
                    continue
                if ch == ">":
                    end_off = pos + 1
                    break
                pos += 1
            if end_off is not None:
                o_line = original_text.count("\n", 0, o_start) + 1
                c_line = original_text.count("\n", 0, end_off - 1) + 1
                if o_line <= target_line <= c_line:
                    candidates.append(o_start)
        if len(candidates) == 1:
            open_tag_start = candidates[0]
        else:
            search_window = "".join(lines[target_line - 1:target_line + 3])
            match = pattern.search(search_window)
            if not match:
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_AMBIGUOUS,
                    reason=f"Cannot locate unambiguous opening <tree tag around line {target_line}.",
                    finding_id=finding.id,
                )
            open_tag_start = line_start_offset + match.start()

    # Verify not inside comment
    prefix = original_text[:open_tag_start]
    if prefix.count("<!--") > prefix.count("-->"):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Opening <tree tag appears to be inside a comment.",
            finding_id=finding.id,
        )

    # Opening tag replacement: from '<' + 1 to '<' + 5 ('tree' -> 'list')
    open_name_start = open_tag_start + 1
    open_name_end = open_tag_start + 5
    if original_text[open_name_start:open_name_end] != "tree":
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Expected 'tree' at offset {open_name_start}, found '{original_text[open_name_start:open_name_end]}'.",
            finding_id=finding.id,
        )

    open_edit = SourceEdit(
        start_byte=open_name_start,
        end_byte=open_name_end,
        replacement="list",
        description="Rename opening tag <tree> to <list>",
    )

    # Check if self-closing (respecting quoted attributes containing '>')
    open_tag_end = -1
    pos = open_name_end
    text_len = len(original_text)
    while pos < text_len:
        ch = original_text[pos]
        if ch in ('"', "'"):
            end_q = original_text.find(ch, pos + 1)
            if end_q == -1:
                break
            pos = end_q + 1
            continue
        if ch == ">":
            open_tag_end = pos
            break
        pos += 1
    if open_tag_end == -1:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Unterminated opening <tree tag.",
            finding_id=finding.id,
        )

    is_self_closing = original_text[open_tag_end - 1] == "/"

    edits: list[SourceEdit] = [open_edit]

    if not is_self_closing:
        # Find matching closing tag </tree>
        close_tag_pos = _find_matching_close_tag(original_text, open_tag_end + 1)
        if close_tag_pos is None:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Cannot locate matching </tree> closing tag for view architecture node.",
                finding_id=finding.id,
            )

        # In '</tree>', 'tree' starts at close_tag_pos + 2
        close_name_start = close_tag_pos + 2
        close_name_end = close_tag_pos + 6
        if original_text[close_name_start:close_name_end] != "tree":
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Expected 'tree' at closing offset {close_name_start}, found '{original_text[close_name_start:close_name_end]}'.",
                finding_id=finding.id,
            )

        close_edit = SourceEdit(
            start_byte=close_name_start,
            end_byte=close_name_end,
            replacement="list",
            description="Rename closing tag </tree> to </list>",
        )
        edits.append(close_edit)

    source_digest = compute_source_digest(original_text)

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=source_digest,
        edits=tuple(edits),
        expected_postconditions=(
            "target_element_tag_is_list",
            "strict_xml_parse_succeeds",
        ),
        required_validators=(
            "xml_strict_parse",
            "rescan_clears_finding",
        ),
        metadata={
            "tag_line": target_line,
            "is_self_closing": is_self_closing,
        },
    )
