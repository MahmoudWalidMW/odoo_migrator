"""Safe CSV migration rewriters."""

import re
from typing import Any

from odoo_migrator.domain.finding import Finding
from odoo_migrator.rules.registry import RuleDefinition
from ..models import FixResult, FixStatus, PatchPlan, SourceEdit, compute_source_digest


def generate_csv_duplicate_xmlid_patch(
    finding: Finding,
    rule: RuleDefinition,
    original_text: str,
    context: dict[str, Any],
) -> PatchPlan | FixResult:
    """Disambiguate duplicate CSV ACL 'id' by appending a sanitized group_id:id suffix when groups differ."""
    import csv

    lines = original_text.splitlines(keepends=True)
    if finding.start_line < 1 or finding.start_line > len(lines):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Finding line out of range.",
            finding_id=finding.id,
        )

    rows = list(csv.reader(lines))
    if not rows:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Empty CSV file.",
            finding_id=finding.id,
        )

    header = [h.strip() for h in rows[0]]
    if "id" not in header or "group_id:id" not in header:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason="CSV lacks 'id' or 'group_id:id' column for safe group-based disambiguation.",
            finding_id=finding.id,
        )

    id_idx = header.index("id")
    grp_idx = header.index("group_id:id")
    target_idx = finding.start_line - 1
    if target_idx >= len(rows) or len(rows[target_idx]) <= max(id_idx, grp_idx):
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_STALE,
            reason="Target CSV row is malformed or missing columns.",
            finding_id=finding.id,
        )

    target_id = rows[target_idx][id_idx].strip()
    target_grp = rows[target_idx][grp_idx].strip()
    if not target_id or not target_grp:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason="Duplicate CSV row has empty 'id' or 'group_id:id'; manual review required.",
            finding_id=finding.id,
        )

    existing_ids: set[str] = set()
    for idx, row in enumerate(rows[1:], start=1):
        if len(row) <= id_idx:
            continue
        rid = row[id_idx].strip()
        if rid:
            existing_ids.add(rid)
        if idx < target_idx and rid == target_id:
            other_grp = row[grp_idx].strip() if len(row) > grp_idx else ""
            if other_grp == target_grp:
                return FixResult(
                    rule_id=rule.rule_id,
                    file_path=finding.file_path,
                    status=FixStatus.SKIPPED_UNSAFE,
                    reason="Duplicate CSV XML ID shares the same group_id:id; manual review required.",
                    finding_id=finding.id,
                )

    grp_tail = re.sub(r"[^A-Za-z0-9_]+", "_", target_grp.split(".")[-1]).strip("_")
    if not grp_tail:
        return FixResult(
            rule_id=rule.rule_id,
            file_path=finding.file_path,
            status=FixStatus.SKIPPED_UNSAFE,
            reason="Could not derive safe group suffix from group_id:id.",
            finding_id=finding.id,
        )

    new_id = f"{target_id}_{grp_tail}"
    suffix_num = 2
    while new_id in existing_ids:
        new_id = f"{target_id}_{grp_tail}_{suffix_num}"
        suffix_num += 1

    line_start = sum(len(line) for line in lines[:target_idx])
    line_text = lines[target_idx]
    if id_idx == 0 and line_text.startswith(target_id):
        edit_start = line_start
        edit_end = line_start + len(target_id)
    else:
        pos = line_text.find(target_id)
        if pos == -1:
            return FixResult(
                rule_id=rule.rule_id,
                file_path=finding.file_path,
                status=FixStatus.SKIPPED_STALE,
                reason="Could not locate duplicate XML ID token on target CSV line.",
                finding_id=finding.id,
            )
        edit_start = line_start + pos
        edit_end = edit_start + len(target_id)

    return PatchPlan(
        finding_id=finding.id,
        rule_id=rule.rule_id,
        file_path=finding.file_path,
        source_digest=compute_source_digest(original_text),
        edits=(
            SourceEdit(
                start_byte=edit_start,
                end_byte=edit_end,
                replacement=new_id,
                description=f"Disambiguate duplicate CSV XML ID '{target_id}' -> '{new_id}' using group_id:id",
            ),
        ),
        expected_postconditions=("csv_duplicate_xmlid_resolved",),
        required_validators=("rescan_clears_finding",),
    )
