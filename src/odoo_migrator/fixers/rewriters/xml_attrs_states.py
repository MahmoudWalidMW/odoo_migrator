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
    for elem in root.iter():
        if isinstance(elem.tag, str) and elem.sourceline == finding.start_line and elem.get("states"):
            target_elem = elem
            break

    if target_elem is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No element with 'states' attribute found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    if target_elem.get("invisible") is not None or target_elem.get("attrs") is not None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Element defines both 'states' and 'invisible'/'attrs'; requires manual merge.",
            finding_id=finding.id,
        )

    states_raw = target_elem.get("states", "")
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

    rhs_str = _format_rhs_literal(rhs)
    if rhs_str is None:
        return None
    if norm_op in ("in", "not in") and not isinstance(rhs, (list, tuple)):
        return None

    xml_op = "&lt;" if norm_op == "<" else "&lt;=" if norm_op == "<=" else norm_op
    return f"{field_name} {xml_op} {rhs_str}"


def _convert_domain_to_expr(val: Any) -> str | None:
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, int) and val in (0, 1):
        return "True" if val == 1 else "False"
    if not isinstance(val, list):
        return None
    if len(val) == 0:
        return "False"

    operators = [item for item in val if isinstance(item, str)]
    leaves = [item for item in val if not isinstance(item, str)]

    if not leaves or len(operators) + len(leaves) != len(val):
        return None

    if any(op not in ("&", "|") for op in operators):
        return None

    # Only auto-convert uniform '&' (or implicit '&') or uniform '|' with exact prefix count
    if operators:
        if len(set(operators)) > 1:
            return None
        if len(operators) != len(leaves) - 1:
            return None
        # Ensure all operators precede leaves or are valid uniform binary chain
        join_op = " or " if operators[0] == "|" else " and "
    else:
        join_op = " and "

    converted_leaves = []
    for leaf in leaves:
        c_leaf = _convert_single_leaf(leaf)
        if c_leaf is None:
            return None
        converted_leaves.append(c_leaf)

    return join_op.join(converted_leaves)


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
    for elem in root.iter():
        if isinstance(elem.tag, str) and elem.sourceline == finding.start_line and elem.get("attrs"):
            target_elem = elem
            break

    if target_elem is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No element with 'attrs' attribute found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    if target_elem.get("states") is not None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="Element defines both 'attrs' and 'states'; requires manual merge.",
            finding_id=finding.id,
        )

    attrs_raw = target_elem.get("attrs", "").strip()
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

    inline_parts: list[str] = []
    for k, v in attrs_dict.items():
        if k not in _ALLOWED_ATTR_KEYS:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Unsupported key '{k}' in attrs dictionary.",
                finding_id=finding.id,
            )
        if target_elem.get(k) is not None:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_AMBIGUOUS,
                reason=f"Element already defines inline attribute '{k}' alongside attrs.",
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
        inline_parts.append(f'{k}="{expr}"')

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

    replacement = " ".join(inline_parts)
    edit = SourceEdit(
        start_byte=tag_start + attr_span[0],
        end_byte=tag_start + attr_span[1],
        replacement=replacement,
        description=f"Convert attrs to inline attributes: {replacement}",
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
