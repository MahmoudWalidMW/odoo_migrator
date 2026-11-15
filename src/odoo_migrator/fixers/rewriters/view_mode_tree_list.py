"""Strict, source-preserving rewriters for XML18-ACT-VIEW-MODE-TREE-001 and PY18-ACT-VIEW-MODE-TREE-001."""

import ast
import re
from typing import Any
from lxml import etree

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest


def _replace_tree_mode_tokens(mode_str: str) -> str:
    """Replace 'tree' mode token with 'list' while preserving whitespace around commas."""
    parts = mode_str.split(",")
    new_parts = []
    for part in parts:
        stripped = part.strip()
        if stripped == "tree":
            idx = part.find("tree")
            new_parts.append(part[:idx] + "list" + part[idx + 4:])
        else:
            new_parts.append(part)
    return ",".join(new_parts)


def _ast_span_to_char_offsets(text: str, node: ast.AST) -> tuple[int, int] | None:
    """Convert AST (lineno, col_offset, end_lineno, end_col_offset) to character offsets in text."""
    if (
        node.lineno is None
        or node.col_offset is None
        or getattr(node, "end_lineno", None) is None
        or getattr(node, "end_col_offset", None) is None
    ):
        return None
    lines = text.splitlines(keepends=True)
    if node.lineno > len(lines) or node.end_lineno > len(lines):
        return None
    line_char_starts = []
    pos = 0
    for line in lines:
        line_char_starts.append(pos)
        pos += len(line)
    start_line_bytes = lines[node.lineno - 1].encode("utf-8")
    end_line_bytes = lines[node.end_lineno - 1].encode("utf-8")
    start_char_col = len(start_line_bytes[: node.col_offset].decode("utf-8"))
    end_char_col = len(end_line_bytes[: node.end_col_offset].decode("utf-8"))
    return (
        line_char_starts[node.lineno - 1] + start_char_col,
        line_char_starts[node.end_lineno - 1] + end_char_col,
    )


def _generate_view_ids_eval_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
) -> PatchPlan | FixResult:
    """Replace 'tree' with 'list' in 'view_mode' dict entries inside <field name='view_ids' eval='...'/>."""
    tag_pattern = re.compile(r"<field\b[^>]*>", re.DOTALL)
    eval_attr_start: int | None = None
    raw_eval: str | None = None
    for tag_match in tag_pattern.finditer(original_text):
        end_line = original_text[: tag_match.end()].count("\n") + 1
        if end_line != finding.start_line:
            continue
        tag_text = tag_match.group(0)
        if not re.search(r"\bname\s*=\s*['\"]view_ids['\"]", tag_text):
            continue
        eval_match = re.search(r"""\beval\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag_text, re.DOTALL)
        if eval_match:
            grp = 1 if eval_match.group(1) is not None else 2
            raw_eval = eval_match.group(grp)
            eval_attr_start = tag_match.start() + eval_match.start(grp)
            break

    if eval_attr_start is None or raw_eval is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate <field name='view_ids' eval='...'> ending at line {finding.start_line}.",
            finding_id=finding.id,
        )

    try:
        tree = ast.parse(raw_eval, mode="eval")
    except SyntaxError as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Cannot parse view_ids eval expression: {exc}",
            finding_id=finding.id,
        )

    edits: list[SourceEdit] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for k, v in zip(node.keys, node.values):
            if not (
                isinstance(k, ast.Constant)
                and k.value == "view_mode"
                and isinstance(v, ast.Constant)
                and isinstance(v.value, str)
            ):
                continue
            modes = [m.strip() for m in v.value.split(",") if m.strip()]
            if "tree" not in modes:
                continue
            span = _ast_span_to_char_offsets(raw_eval, v)
            if span is None:
                continue
            v_start, v_end = span
            literal_text = raw_eval[v_start:v_end]
            if len(literal_text) < 2 or literal_text[0] not in ("'", '"') or literal_text[-1] != literal_text[0]:
                continue
            old_inner = literal_text[1:-1]
            new_inner = _replace_tree_mode_tokens(old_inner)
            if new_inner == old_inner:
                continue
            edits.append(
                SourceEdit(
                    start_byte=eval_attr_start + v_start + 1,
                    end_byte=eval_attr_start + v_end - 1,
                    replacement=new_inner,
                    description=f"Replace 'tree' with 'list' in view_ids eval view_mode ('{old_inner}' -> '{new_inner}')",
                )
            )

    if not edits:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason="view_ids eval no longer contains 'tree' in view_mode.",
            finding_id=finding.id,
        )

    edits.sort(key=lambda e: e.start_byte)
    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=tuple(edits),
        expected_postconditions=("view_mode_uses_list", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_act_view_mode_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace 'tree' mode token with 'list' in <field name='view_mode'> on ir.actions.act_window."""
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
    for rec in root.xpath(
        ".//record[@model='ir.actions.act_window'] | "
        ".//record[@model='ir.actions.act_window.view'] | "
        ".//act_window | "
        ".//field[@name='view_ids']//record"
    ):
        for field in rec.xpath("./field[@name='view_mode'] | ./field[@name='view_ids'][@eval]"):
            if finding.start_line and field.sourceline == finding.start_line:
                target_elem = field
                break
        if target_elem is not None:
            break

    if target_elem is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <field name='view_mode'> or <field name='view_ids' eval='...'> found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    if target_elem.get("name") == "view_ids" and target_elem.get("eval") is not None:
        return _generate_view_ids_eval_patch(finding, rule, original_text)

    raw_val = target_elem.text or ""
    modes = [m.strip() for m in raw_val.split(",") if m.strip()]
    if "tree" not in modes:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason="view_mode field no longer contains 'tree'.",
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
    pattern = re.compile(r"(<field\b[^>]*\bname\s*=\s*['\"]view_mode['\"][^>]*>)([^<]+)(</field>)")
    match = pattern.search(line_text)
    if not match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate single-line <field name='view_mode'> text at line {finding.start_line}.",
            finding_id=finding.id,
        )

    val_start = line_start + match.start(2)
    val_end = line_start + match.end(2)
    old_val = match.group(2)
    new_val = _replace_tree_mode_tokens(old_val)

    if new_val == old_val:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason="No 'tree' token to replace.",
            finding_id=finding.id,
        )

    edit = SourceEdit(
        start_byte=val_start,
        end_byte=val_end,
        replacement=new_val,
        description=f"Replace 'tree' with 'list' in view_mode ('{old_val}' -> '{new_val}')",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("view_mode_uses_list", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_xml_view_type_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace 'tree' with 'list' in <field name='type'> on ir.ui.view records."""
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
    for rec in root.xpath(".//record[@model='ir.ui.view']"):
        for field in rec.xpath("./field[@name='type']"):
            if finding.start_line and field.sourceline == finding.start_line:
                target_elem = field
                break
        if target_elem is not None:
            break

    if target_elem is None:
        for field in root.xpath(".//field[@name='type']"):
            if finding.start_line and field.sourceline == finding.start_line:
                target_elem = field
                break

    if target_elem is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No <field name='type'> found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    raw_val = (target_elem.text or "").strip()
    if raw_val != "tree":
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason=f"type field value is '{raw_val}', not 'tree'.",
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
    pattern = re.compile(r"(<field\b[^>]*\bname\s*=\s*['\"]type['\"][^>]*>)([ \t]*)tree([ \t]*)(</field>)")
    match = pattern.search(line_text)
    if not match:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Cannot locate single-line <field name='type'>tree</field> at line {finding.start_line}.",
            finding_id=finding.id,
        )

    val_start = line_start + match.start(2) + len(match.group(2))
    val_end = val_start + len("tree")

    edit = SourceEdit(
        start_byte=val_start,
        end_byte=val_end,
        replacement="list",
        description="Replace 'tree' with 'list' in ir.ui.view <field name='type'>",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("view_type_uses_list", "strict_xml_parse_succeeds"),
        required_validators=("xml_strict_parse", "rescan_clears_finding"),
    )


def generate_py_act_view_mode_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Replace 'tree' mode token with 'list' in Python dict 'view_mode' entries."""
    try:
        tree = ast.parse(original_text)
    except Exception as exc:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason=f"Python AST parse failed: {exc}",
            finding_id=finding.id,
        )

    target_val_node: ast.Constant | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if (
                    isinstance(k, ast.Constant)
                    and k.value == "view_mode"
                    and isinstance(v, ast.Constant)
                    and isinstance(v.value, str)
                ):
                    if k.lineno == finding.start_line or v.lineno == finding.start_line:
                        target_val_node = v
                        break
        if target_val_node is not None:
            break

    if target_val_node is None:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason=f"No 'view_mode' dict string entry found at line {finding.start_line}.",
            finding_id=finding.id,
        )

    old_mode_str = target_val_node.value
    modes = [m.strip() for m in old_mode_str.split(",") if m.strip()]
    if "tree" not in modes:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_ALREADY_FIXED,
            reason="Dict 'view_mode' no longer contains 'tree'.",
            finding_id=finding.id,
        )

    if (
        target_val_node.lineno is None
        or target_val_node.col_offset is None
        or target_val_node.end_lineno is None
        or target_val_node.end_col_offset is None
    ):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason="AST node lacks exact span coordinates.",
            finding_id=finding.id,
        )

    lines = original_text.splitlines(keepends=True)
    start_char = (
        sum(len(line) for line in lines[:target_val_node.lineno - 1])
        + len(lines[target_val_node.lineno - 1].encode("utf-8")[:target_val_node.col_offset].decode("utf-8"))
    )
    end_char = (
        sum(len(line) for line in lines[:target_val_node.end_lineno - 1])
        + len(lines[target_val_node.end_lineno - 1].encode("utf-8")[:target_val_node.end_col_offset].decode("utf-8"))
    )
    raw_literal = original_text[start_char:end_char]
    if len(raw_literal) < 2 or raw_literal[0] not in ("'", '"') or raw_literal[-1] != raw_literal[0]:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_AMBIGUOUS,
            reason=f"Unsupported string literal format: {raw_literal!r}",
            finding_id=finding.id,
        )

    quote_char = raw_literal[0]
    new_mode_str = _replace_tree_mode_tokens(old_mode_str)
    replacement = f"{quote_char}{new_mode_str}{quote_char}"

    edit = SourceEdit(
        start_byte=start_char,
        end_byte=end_char,
        replacement=replacement,
        description=f"Replace 'tree' with 'list' in view_mode dict ('{old_mode_str}' -> '{new_mode_str}')",
    )

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(edit,),
        expected_postconditions=("dict_view_mode_uses_list",),
        required_validators=("python_ast_parse", "rescan_clears_finding"),
    )
