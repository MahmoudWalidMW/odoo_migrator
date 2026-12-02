"""Strict, source-preserving rewriters for XML17-VIEW-STATES-001 and XML17-VIEW-ATTRS-001."""

import ast
import re
from typing import Any
from lxml import etree

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest

_VALID_IDENTIFIER = re.compile(r"^(?:parent\.)?[a-zA-Z_][a-zA-Z0-9_]*$")
_ALLOWED_ATTR_KEYS = ("invisible", "readonly", "required", "column_invisible")


def _find_attr_span_in_tag(tag_text: str, attr_name: str) -> tuple[int, int] | None:
    """Find exact (start, end) slice of `attr_name="..."` or `attr_name='...'` within an opening tag."""
    pattern = re.compile(rf"\b{re.escape(attr_name)}\s*=\s*(?:\"[^\"]*\"|'[^']*')", re.DOTALL)
    matches = list(pattern.finditer(tag_text))
    if len(matches) != 1:
        return None
    return matches[0].start(), matches[0].end()


def _find_opening_tag_span(
    original_text: str,
    start_line: int,
    tag_name: str,
    required_attr: str | None = None,
) -> tuple[int, int] | None:
    """Locate the (start_offset, end_offset) of `<tag_name ...>` matching lxml sourceline `start_line`."""
    pattern = re.compile(rf"<{re.escape(tag_name)}(?=[\s>/])")
    length = len(original_text)
    candidates: list[tuple[int, int]] = []

    for match in pattern.finditer(original_text):
        open_start = match.start()
        prefix = original_text[:open_start]
        if prefix.count("<!--") > prefix.count("-->"):
            continue
        pos = open_start + len(tag_name) + 1
        end_offset = None
        while pos < length:
            ch = original_text[pos]
            if ch in ("'", '"'):
                end_q = original_text.find(ch, pos + 1)
                if end_q == -1:
                    break
                pos = end_q + 1
                continue
            if ch == ">":
                end_offset = pos + 1
                break
            pos += 1
        if end_offset is None:
            continue
        open_line = original_text.count("\n", 0, open_start) + 1
        close_line = original_text.count("\n", 0, end_offset - 1) + 1
        if open_line <= start_line <= close_line:
            if required_attr is None or _find_attr_span_in_tag(original_text[open_start:end_offset], required_attr) is not None:
                candidates.append((open_start, end_offset))

    if len(candidates) == 1:
        return candidates[0]
    return None


def generate_xml_states_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Convert simple `states="..."` attribute on an XML view element to `invisible="state ..."`."""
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
    is_attribute_node = False
    for elem in root.iter():
        if isinstance(elem.tag, str) and elem.sourceline == finding.start_line:
            if elem.get("states"):
                target_elem = elem
                break
            if elem.tag == "attribute" and elem.get("name") == "states" and (elem.text or "").strip():
                target_elem = elem
                is_attribute_node = True
                break

    if target_elem is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No element with 'states' attribute found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    if not is_attribute_node and (target_elem.get("invisible") is not None or target_elem.get("attrs") is not None):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Element defines both 'states' and 'invisible'/'attrs'; requires manual merge.",
            finding_id=finding.id,
        )

    states_raw = (target_elem.text or "").strip() if is_attribute_node else target_elem.get("states", "")
    states_list = [s.strip() for s in states_raw.split(",") if s.strip()]
    if not states_list or not all(_VALID_IDENTIFIER.match(s) for s in states_list):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Non-standard state tokens in states={states_raw!r}.",
            finding_id=finding.id,
        )

    if len(states_list) == 1:
        expr = f"state != '{states_list[0]}'"
    else:
        quoted = ", ".join(f"'{s}'" for s in states_list)
        expr = f"state not in ({quoted})"

    if is_attribute_node:
        parent = target_elem.getparent()
        if parent is not None and any(
            sib is not target_elem and sib.tag == "attribute" and sib.get("name") in ("invisible", "attrs")
            for sib in parent
        ):
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Sibling <attribute name='invisible'> already exists in xpath block.",
                finding_id=finding.id,
            )
        tag_span = _find_opening_tag_span(original_text, finding.start_line, "attribute", required_attr="name")
        if tag_span is None:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Cannot locate opening <attribute> tag at line {finding.start_line}.",
                finding_id=finding.id,
            )
        close_idx = original_text.find("</attribute>", tag_span[1])
        if close_idx == -1:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Cannot locate closing </attribute> tag.",
                finding_id=finding.id,
            )
        edit = SourceEdit(
            start_byte=tag_span[0],
            end_byte=close_idx + len("</attribute>"),
            replacement=f'<attribute name="invisible">{expr}</attribute>',
            description=f"Convert <attribute name='states'> to <attribute name='invisible'>{expr}</attribute>",
        )
        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=(edit,),
            expected_postconditions=("states_converted_to_invisible", "strict_xml_parse_succeeds"),
            required_validators=("xml_strict_parse", "rescan_clears_finding"),
        )

    tag_span = _find_opening_tag_span(original_text, finding.start_line, target_elem.tag, required_attr="states")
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
    attr_span = _find_attr_span_in_tag(tag_text, "states")
    if attr_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot unambiguously locate states attribute in opening tag.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=tag_start + attr_span[0],
        end_byte=tag_start + attr_span[1],
        replacement=f'invisible="{expr}"',
        description=f"Convert states='{states_raw}' to invisible=\"{expr}\"",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("states_converted_to_invisible", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def _format_rhs_literal(rhs: Any) -> str | None:
    if isinstance(rhs, bool):
        return "True" if rhs else "False"
    if rhs is None:
        return "False"
    if isinstance(rhs, (int, float)):
        return repr(rhs)
    if isinstance(rhs, str):
        if '"' in rhs or "'" in rhs or "&" in rhs or "<" in rhs or ">" in rhs:
            return None
        return f"'{rhs}'"
    if isinstance(rhs, (list, tuple)):
        formatted_items = []
        for item in rhs:
            f_item = _format_rhs_literal(item)
            if f_item is None:
                return None
            formatted_items.append(f_item)
        if len(formatted_items) == 1:
            return f"({formatted_items[0]},)"
        return f"({', '.join(formatted_items)})"
    return None


def _convert_single_leaf(leaf: Any) -> str | None:
    if not isinstance(leaf, (tuple, list)) or len(leaf) != 3:
        return None
    field_name, op, rhs = leaf
    if not isinstance(field_name, str) or not _VALID_IDENTIFIER.match(field_name):
        return None
    if not isinstance(op, str):
        return None
    norm_op = op.strip()
    if norm_op == "=":
        norm_op = "=="
    elif norm_op == "<>":
        norm_op = "!="
    if norm_op not in ("==", "!=", "<", "<=", ">", ">=", "in", "not in"):
        return None

    if norm_op in ("in", "not in") and isinstance(rhs, str):
        rhs = (rhs,)
    rhs_str = _format_rhs_literal(rhs)
    if rhs_str is None:
        return None
    if norm_op in ("in", "not in") and not isinstance(rhs, (list, tuple)):
        return None

    xml_op = "&lt;" if norm_op == "<" else "&lt;=" if norm_op == "<=" else norm_op
    return f"{field_name} {xml_op} {rhs_str}"


def _parse_prefix_domain(tokens: list[Any], idx: int) -> tuple[str, str, int] | None:
    """Parse one prefix domain sub-expression starting at idx; returns (expr, top_op, next_idx)."""
    if idx >= len(tokens):
        return None
    tok = tokens[idx]
    if isinstance(tok, str):
        if tok == "!":
            sub = _parse_prefix_domain(tokens, idx + 1)
            if sub is None:
                return None
            sub_expr, sub_op, next_idx = sub
            if sub_op in ("and", "or"):
                return f"not ({sub_expr})", "not", next_idx
            return f"not ({sub_expr})", "not", next_idx
        if tok in ("&", "|"):
            left = _parse_prefix_domain(tokens, idx + 1)
            if left is None:
                return None
            left_expr, left_op, idx2 = left
            right = _parse_prefix_domain(tokens, idx2)
            if right is None:
                return None
            right_expr, right_op, idx3 = right
            join_word = "or" if tok == "|" else "and"
            if left_op in ("and", "or") and left_op != join_word:
                left_expr = f"({left_expr})"
            if right_op in ("and", "or") and right_op != join_word:
                right_expr = f"({right_expr})"
            return f"{left_expr} {join_word} {right_expr}", join_word, idx3
        return None

    leaf_str = _convert_single_leaf(tok)
    if leaf_str is None:
        return None
    return leaf_str, "leaf", idx + 1


def _convert_domain_to_expr(val: Any) -> str | None:
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, int) and val in (0, 1):
        return "True" if val == 1 else "False"
    if not isinstance(val, list):
        return None
    if len(val) == 0:
        return "False"

    parts: list[tuple[str, str]] = []
    idx = 0
    while idx < len(val):
        parsed = _parse_prefix_domain(val, idx)
        if parsed is None:
            return None
        expr_str, top_op, idx = parsed
        parts.append((expr_str, top_op))

    if len(parts) == 1:
        return parts[0][0]

    formatted_parts = [
        f"({expr_str})" if top_op == "or" else expr_str
        for expr_str, top_op in parts
    ]
    return " and ".join(formatted_parts)


def _is_inside_list_or_tree(elem: Any) -> bool:
    """Return True if the nearest view container ancestor of elem is <tree> or <list>."""
    for anc in elem.iterancestors():
        if not isinstance(anc.tag, str):
            continue
        if anc.tag == "field" and anc.get("name") == "arch":
            return False
        if anc.tag in {"list", "tree"}:
            return True
        if anc.tag in {"form", "kanban", "search"}:
            return False
        if anc.tag == "xpath" and anc.get("expr"):
            last_tags = re.findall(r"(?://|/)(tree|list|form|kanban|search)\b", anc.get("expr") or "")
            if last_tags:
                return last_tags[-1] in {"tree", "list"}
    return False


def generate_xml_attrs_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Convert simple deterministic `attrs="{...}"` into inline `invisible`/`readonly`/`required` attributes."""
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
    is_attribute_node = False
    for elem in root.iter():
        if isinstance(elem.tag, str) and elem.sourceline == finding.start_line:
            if elem.get("attrs"):
                target_elem = elem
                break
            if elem.tag == "attribute" and elem.get("name") == "attrs" and (elem.text or "").strip():
                target_elem = elem
                is_attribute_node = True
                break

    if target_elem is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No element with 'attrs' attribute found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    if not is_attribute_node and target_elem.get("states") is not None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Element defines both 'attrs' and 'states'; requires manual merge.",
            finding_id=finding.id,
        )

    attrs_raw = (target_elem.text or "").strip() if is_attribute_node else target_elem.get("attrs", "").strip()
    try:
        attrs_dict = ast.literal_eval(attrs_raw)
    except Exception:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="attrs expression contains non-literal or dynamic symbols; requires manual review.",
            finding_id=finding.id,
        )

    if not isinstance(attrs_dict, dict) or not attrs_dict:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="attrs value is not a non-empty dictionary.",
            finding_id=finding.id,
        )

    in_list_or_tree = _is_inside_list_or_tree(target_elem)

    if is_attribute_node:
        parent = target_elem.getparent()
        attr_tags: list[str] = []
        for k, v in attrs_dict.items():
            if k not in _ALLOWED_ATTR_KEYS:
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_AMBIGUOUS,
                    reason=f"Unsupported key '{k}' in attrs dictionary.",
                    finding_id=finding.id,
                )
            expr = _convert_domain_to_expr(v)
            if expr is None:
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_AMBIGUOUS,
                    reason=f"Domain for '{k}' in attrs is too complex for mechanical conversion.",
                    finding_id=finding.id,
                )
            out_key = k
            if (
                in_list_or_tree
                and k == "invisible"
                and "column_invisible" not in attrs_dict
                and re.search(r"\bparent\.", expr)
            ):
                out_key = "column_invisible"
            if parent is not None and any(
                sib is not target_elem and sib.tag == "attribute" and sib.get("name") == out_key
                for sib in parent
            ):
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_AMBIGUOUS,
                    reason=f"Sibling <attribute name='{out_key}'> already exists in xpath block.",
                    finding_id=finding.id,
                )
            attr_tags.append(f'<attribute name="{out_key}">{expr}</attribute>')

        tag_span = _find_opening_tag_span(original_text, finding.start_line, "attribute", required_attr="name")
        if tag_span is None:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Cannot locate opening <attribute> tag at line {finding.start_line}.",
                finding_id=finding.id,
            )
        close_idx = original_text.find("</attribute>", tag_span[1])
        if close_idx == -1:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Cannot locate closing </attribute> tag.",
                finding_id=finding.id,
            )
        line_start = original_text.rfind("\n", 0, tag_span[0]) + 1
        indent = original_text[line_start:tag_span[0]]
        if not indent.strip():
            join_sep = f"\n{indent}"
        else:
            join_sep = "\n"
        replacement = join_sep.join(attr_tags)
        edit = SourceEdit(
            start_byte=tag_span[0],
            end_byte=close_idx + len("</attribute>"),
            replacement=replacement,
            description="Convert <attribute name='attrs'> into inline attribute elements",
        )
        return PatchPlan(
            finding_id=finding.id,
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            source_digest=compute_source_digest(original_text),
            edits=(edit,),
            expected_postconditions=("attrs_converted_to_inline", "strict_xml_parse_succeeds"),
            required_validators=("xml_strict_parse", "rescan_clears_finding"),
        )

    tag_span = _find_opening_tag_span(original_text, finding.start_line, target_elem.tag, required_attr="attrs")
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
    attr_span = _find_attr_span_in_tag(tag_text, "attrs")
    if attr_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot unambiguously locate attrs attribute in opening tag.",
            finding_id=finding.id,
        )

    inline_parts: list[str] = []
    merged_edits: list[SourceEdit] = []
    for k, v in attrs_dict.items():
        if k not in _ALLOWED_ATTR_KEYS:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Unsupported key '{k}' in attrs dictionary.",
                finding_id=finding.id,
            )
        expr = _convert_domain_to_expr(v)
        if expr is None:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Domain for '{k}' in attrs is too complex for mechanical conversion.",
                finding_id=finding.id,
            )
        out_key = k
        if (
            in_list_or_tree
            and k == "invisible"
            and "column_invisible" not in attrs_dict
            and (re.search(r"\bparent\.", expr) or (target_elem.tag == "field" and expr in ("True", "False")))
        ):
            out_key = "column_invisible"
        existing_val = target_elem.get(out_key)
        if existing_val is not None:
            existing_span = _find_attr_span_in_tag(tag_text, out_key)
            if existing_span is None or '"' in existing_val:
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_AMBIGUOUS,
                    reason=f"Element already defines inline attribute '{out_key}' alongside attrs.",
                    finding_id=finding.id,
                )
            existing_clean = (
                existing_val.strip()
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            if existing_clean in ("0", "False", "false", ""):
                combined_expr = expr
            elif existing_clean in ("1", "True", "true"):
                combined_expr = "True"
            else:
                combined_expr = f"({existing_clean}) or ({expr})"
            merged_edits.append(
                SourceEdit(
                    start_byte=tag_start + existing_span[0],
                    end_byte=tag_start + existing_span[1],
                    replacement=f'{out_key}="{combined_expr}"',
                    description=f"Merge attrs['{k}'] into existing {out_key} attribute",
                )
            )
        else:
            inline_parts.append(f'{out_key}="{expr}"')

    if inline_parts:
        replacement = " ".join(inline_parts)
        edits = tuple(
            merged_edits
            + [
                SourceEdit(
                    start_byte=tag_start + attr_span[0],
                    end_byte=tag_start + attr_span[1],
                    replacement=replacement,
                    description=f"Convert attrs to inline attributes: {replacement}",
                )
            ]
        )
    else:
        rm_start = attr_span[0]
        while rm_start > 0 and tag_text[rm_start - 1] in (" ", "\t"):
            rm_start -= 1
        edits = tuple(
            merged_edits
            + [
                SourceEdit(
                    start_byte=tag_start + rm_start,
                    end_byte=tag_start + attr_span[1],
                    replacement="",
                    description="Remove merged attrs attribute",
                )
            ]
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=edits,
        expected_postconditions=("attrs_converted_to_inline", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_list_column_invisible_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Convert unconditional invisible='1'/'True' on a <tree>/<list> <field> into column_invisible='True'."""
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
        if isinstance(elem.tag, str) and elem.tag == "field" and elem.sourceline == finding.start_line:
            if (elem.get("invisible") or "").strip() in {"1", "True", "true"}:
                target_elem = elem
                break

    if target_elem is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <field> with unconditional invisible found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    if target_elem.get("column_invisible") is not None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Field already defines column_invisible.",
            finding_id=finding.id,
        )
    attrs_raw = target_elem.get("attrs")
    if attrs_raw is not None:
        try:
            attrs_val = ast.literal_eval(attrs_raw.strip())
        except Exception:
            attrs_val = None
        if not isinstance(attrs_val, dict) or "invisible" in attrs_val or "column_invisible" in attrs_val:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason="Field already defines attrs with invisible/column_invisible or unparseable attrs.",
                finding_id=finding.id,
            )

    tag_span = _find_opening_tag_span(original_text, finding.start_line, "field", required_attr="invisible")
    if tag_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot unambiguously locate <field> opening tag at line {finding.start_line}.",
            finding_id=finding.id,
        )

    tag_start, tag_end = tag_span
    tag_text = original_text[tag_start:tag_end]
    attr_span = _find_attr_span_in_tag(tag_text, "invisible")
    if attr_span is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot unambiguously locate invisible attribute in <field> tag.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=tag_start + attr_span[0],
        end_byte=tag_start + attr_span[1],
        replacement='column_invisible="True"',
        description="Replace invisible='1'/'True' with column_invisible='True' on list/tree column",
    )
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("list_column_invisible_updated", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_qweb_t_esc_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace deprecated t-esc attribute with t-out in server-side QWeb templates."""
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

    matching_elems = [
        elem for elem in root.iter()
        if isinstance(elem.tag, str) and elem.sourceline == finding.start_line and "t-esc" in elem.attrib
    ]
    if not matching_elems:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No element with 't-esc' found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    fixable_elems = [elem for elem in matching_elems if "t-out" not in elem.attrib]
    if not fixable_elems:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Element defines both 't-esc' and 't-out'.",
            finding_id=finding.id,
        )

    edits: list[SourceEdit] = []
    for tag_name in sorted({elem.tag for elem in fixable_elems}):
        pattern = re.compile(rf"<{re.escape(tag_name)}(?=[\s>/])")
        length = len(original_text)
        for match in pattern.finditer(original_text):
            open_start = match.start()
            prefix = original_text[:open_start]
            if prefix.count("<!--") > prefix.count("-->"):
                continue
            pos = open_start + len(tag_name) + 1
            end_offset = None
            while pos < length:
                ch = original_text[pos]
                if ch in ("'", '"'):
                    end_q = original_text.find(ch, pos + 1)
                    if end_q == -1:
                        break
                    pos = end_q + 1
                    continue
                if ch == ">":
                    end_offset = pos + 1
                    break
                pos += 1
            if end_offset is None:
                continue
            open_line = original_text.count("\n", 0, open_start) + 1
            close_line = original_text.count("\n", 0, end_offset - 1) + 1
            if not (open_line <= finding.start_line <= close_line):
                continue
            tag_text = original_text[open_start:end_offset]
            if _find_attr_span_in_tag(tag_text, "t-out") is not None:
                continue
            attr_span = _find_attr_span_in_tag(tag_text, "t-esc")
            if attr_span is None:
                continue
            edits.append(SourceEdit(
                start_byte=open_start + attr_span[0],
                end_byte=open_start + attr_span[0] + len("t-esc"),
                replacement="t-out",
                description="Replace deprecated QWeb attribute 't-esc' with 't-out'",
            ))

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate 't-esc' attribute at line {finding.start_line}.",
            finding_id=finding.id,
        )

    edits.sort(key=lambda e: e.start_byte)
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("qweb_t_esc_replaced_by_t_out", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_legacy_openerp_root_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace obsolete <openerp> / </openerp> root XML tags with <odoo> / </odoo>."""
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

    if root.tag != "openerp":
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason="Root XML tag is no longer '<openerp>'.",
            finding_id=finding.id,
        )

    open_matches = [
        m for m in re.finditer(r"<openerp(?=[\s>/])", original_text)
        if original_text[:m.start()].count("<!--") == original_text[:m.start()].count("-->")
    ]
    close_matches = [
        m for m in re.finditer(r"</openerp(?=\s*>)", original_text)
        if original_text[:m.start()].count("<!--") == original_text[:m.start()].count("-->")
    ]
    if len(open_matches) != 1 or len(close_matches) > 1:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Cannot unambiguously locate single root <openerp> / </openerp> pair.",
            finding_id=finding.id,
        )

    edits: list[SourceEdit] = [
        SourceEdit(
            start_byte=open_matches[0].start(),
            end_byte=open_matches[0].end(),
            replacement="<odoo",
            description="Replace opening <openerp> root tag with <odoo>",
        )
    ]
    if len(close_matches) == 1:
        edits.append(
            SourceEdit(
                start_byte=close_matches[0].start(),
                end_byte=close_matches[0].end(),
                replacement="</odoo",
                description="Replace closing </openerp> root tag with </odoo>",
            )
        )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("openerp_root_replaced_by_odoo", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )
