"""Unit tests for patch models, source edits, digests, and accounting."""

import pytest

from odoo_migrator.fixers.models import (
    FixAccounting,
    FixResult,
    FixStatus,
    PatchPlan,
    SourceEdit,
    compute_source_digest,
)


def test_source_edit_application():
    text = "The quick brown fox"
    edit = SourceEdit(start_byte=4, end_byte=9, replacement="slow", description="replace quick")
    assert edit.apply(text) == "The slow brown fox"


def test_patch_plan_apply_in_memory_non_overlapping():
    original = "<a><tree><leaf/></tree></a>"
    # edits: rename tree -> list (opening 3:7, closing 21:25)
    edit1 = SourceEdit(start_byte=4, end_byte=8, replacement="list")
    edit2 = SourceEdit(start_byte=18, end_byte=22, replacement="list")
    plan = PatchPlan(
        finding_id="f1",
        rule_id="XML18-VIEW-TREE-LIST-001",
        file_path="views.xml",
        source_digest=compute_source_digest(original),
        edits=(edit1, edit2),
    )
    result = plan.apply_in_memory(original)
    assert result == "<a><list><leaf/></list></a>"


def test_patch_plan_rejects_overlapping_edits():
    original = "abcdef"
    edit1 = SourceEdit(start_byte=1, end_byte=4, replacement="X")
    edit2 = SourceEdit(start_byte=3, end_byte=5, replacement="Y")
    plan = PatchPlan(
        finding_id="f1",
        rule_id="RULE1",
        file_path="f.txt",
        source_digest=compute_source_digest(original),
        edits=(edit1, edit2),
    )
    with pytest.raises(ValueError, match="Overlapping edits detected"):
        plan.apply_in_memory(original)
def test_source_edit_rejects_negative_or_inverted_offsets():
    with pytest.raises(ValueError, match="start_byte must be non-negative"):
        SourceEdit(start_byte=-1, end_byte=5, replacement="x")

    with pytest.raises(ValueError, match="cannot be less than start_byte"):
        SourceEdit(start_byte=10, end_byte=5, replacement="x")


def test_patch_plan_rejects_edits_outside_source_length():
    original = "short"
    edit = SourceEdit(start_byte=2, end_byte=10, replacement="longer")
    plan = PatchPlan(
        finding_id="f1",
        rule_id="RULE1",
        file_path="f.txt",
        source_digest=compute_source_digest(original),
        edits=(edit,),
    )
    with pytest.raises(ValueError, match="exceeds source length"):
        plan.apply_in_memory(original)


def test_patch_plan_rejects_duplicate_edit_spans():
    original = "abcdefghij"
    edit1 = SourceEdit(start_byte=2, end_byte=5, replacement="123")
    edit2 = SourceEdit(start_byte=2, end_byte=5, replacement="456")
    plan = PatchPlan(
        finding_id="f1",
        rule_id="RULE1",
        file_path="f.txt",
        source_digest=compute_source_digest(original),
        edits=(edit1, edit2),
    )
    with pytest.raises(ValueError, match="Duplicate edit span detected"):
        plan.apply_in_memory(original)

def test_source_digest_deterministic():
    text1 = "<record id='test'></record>\n"
    text2 = "<record id='test'></record>\n"
    text3 = "<record id='test2'></record>\n"
    assert compute_source_digest(text1) == compute_source_digest(text2)
    assert compute_source_digest(text1) != compute_source_digest(text3)


def test_fix_accounting():
    acc = FixAccounting(findings_detected=3)
    res1 = FixResult(
        rule_id="R1",
        file_path="mod/view1.xml",
        status=FixStatus.APPLIED,
        reason="Fixed",
        changed=True,
    )
    res2 = FixResult(
        rule_id="R1",
        file_path="mod/view1.xml",
        status=FixStatus.APPLIED,
        reason="Fixed 2nd finding in same file",
        changed=True,
    )
    res3 = FixResult(
        rule_id="R2",
        file_path="mod/view2.xml",
        status=FixStatus.FAILED_VALIDATION,
        reason="Invalid XML",
        changed=False,
    )

    acc.record(res1)
    acc.record(res2)
    acc.record(res3)

    assert acc.findings_detected == 3
    assert acc.patches_applied == 2
    assert acc.patches_validated == 2
    assert acc.patches_rejected == 1
    # Multiple findings in the same file must count as 1 unique file modified
    assert acc.files_modified_count == 1
    assert "mod/view1.xml" in acc.files_modified
