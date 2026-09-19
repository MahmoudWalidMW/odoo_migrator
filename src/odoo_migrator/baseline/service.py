"""Baseline creation, loading, strict compatibility validation, and waiver application."""

import json
import os
from pathlib import Path
import tempfile
from typing import Any

from odoo_migrator.domain.enums import Confidence, FindingStatus, Impact
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport
from .models import BaselineEntry, BaselineFile

PROTECTED_SOURCE_TREES = (
    "/home/mahmoudwalid/odoo_workspace/odoo_versions/v19/odoo19",
    "/home/mahmoudwalid/odoo_workspace/odoo_versions/v19/enterprise-19.0",
)


class BaselineIncompatibleError(Exception):
    """Raised when a baseline file is corrupted or incompatible with the current run."""
    pass


def assert_safe_baseline_write_target(path: Path) -> None:
    """Ensure baseline file is never written into protected Odoo reference source trees."""
    resolved = str(path.resolve())
    for protected in PROTECTED_SOURCE_TREES:
        if resolved.startswith(protected):
            raise PermissionError(
                f"Writing into protected Odoo reference directory is strictly forbidden: {resolved}"
            )


def write_baseline_file(baseline: BaselineFile, output_path: Path | str) -> Path:
    """Write baseline file deterministically using atomic replacement."""
    path = Path(output_path).resolve()
    assert_safe_baseline_write_target(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    content = baseline.to_json(indent=2)

    fd, tmp_path_str = tempfile.mkstemp(
        prefix=f".{path.name}.tmp_",
        dir=path.parent,
        text=True,
    )
    tmp_path = Path(tmp_path_str)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    return path


def create_baseline(
    findings: list[Finding],
    output_path: Path | str,
    source_version: int,
    target_version: int,
    config_fingerprint: str = "",
    rule_set_fingerprint: str = "",
    reason: str = "",
    force: bool = False,
) -> BaselineFile:
    """
    Create and persist a new baseline from detected findings.
    
    Strict Safety Rules:
    - Blocker or high-confidence findings require an explicit waiver reason.
    - If required reason is missing, raises ValueError and writes NO baseline file.
    - File writes are atomic.
    """
    path = Path(output_path).resolve()
    if path.exists() and not force:
        raise FileExistsError(f"Baseline file already exists: {path}. Use --force to overwrite.")

    clean_reason = reason.strip()

    entries: list[BaselineEntry] = []
    for f in findings:
        requires_reason = (
            f.impact == Impact.BLOCKER
            or f.confidence in (Confidence.HIGH, Confidence.CONFIRMED)
        )
        if requires_reason and not clean_reason:
            raise ValueError(
                f"Waiver reason is required for blocker/high findings (e.g. rule '{f.rule_id}'). "
                f"Provide --reason '<rationale>' to create baseline."
            )

        entry_reason = clean_reason if requires_reason else (clean_reason or "Low confidence review baseline")
        entries.append(
            BaselineEntry(
                fingerprint=f.fingerprint,
                rule_id=f.rule_id,
                file_path=f.file_path,
                impact=f.impact.value,
                confidence=f.confidence.value,
                reason=entry_reason,
            )
        )

    # Sort entries deterministically by fingerprint
    entries.sort(key=lambda e: e.fingerprint)

    baseline = BaselineFile(
        schema_version=1,
        source_version=source_version,
        target_version=target_version,
        config_fingerprint=config_fingerprint,
        rule_set_fingerprint=rule_set_fingerprint,
        entries=entries,
    )

    write_baseline_file(baseline, path)
    return baseline


def load_and_validate_baseline(
    baseline_path: Path | str,
    source_version: int,
    target_version: int,
    current_config_fingerprint: str | None = None,
    current_rule_set_fingerprint: str | None = None,
) -> BaselineFile:
    """
    Load and strictly validate a baseline file against migration run context.
    Any incompatibility aborts baseline application (zero findings suppressed).
    """
    path = Path(baseline_path).resolve()
    if not path.exists():
        raise BaselineIncompatibleError(f"Baseline file not found: {baseline_path}")

    try:
        content = path.read_text(encoding="utf-8")
        data = json.loads(content)
    except Exception as e:
        raise BaselineIncompatibleError(f"Corrupted baseline file '{baseline_path}': invalid JSON: {e}") from e

    if not isinstance(data, dict):
        raise BaselineIncompatibleError(f"Invalid baseline structure in '{baseline_path}': expected JSON object.")

    try:
        baseline = BaselineFile.from_dict(data)
    except Exception as e:
        raise BaselineIncompatibleError(f"Invalid baseline in '{baseline_path}': {e}") from e

    # 1. Version checks
    if baseline.source_version != source_version:
        raise BaselineIncompatibleError(
            f"Baseline source version mismatch: baseline is for v{baseline.source_version}, "
            f"current run is v{source_version}."
        )

    if baseline.target_version != target_version:
        raise BaselineIncompatibleError(
            f"Baseline target version mismatch: baseline is for v{baseline.target_version}, "
            f"current run is v{target_version}."
        )

    # 2. Duplicate fingerprint detection
    seen_fps: set[str] = set()
    for entry in baseline.entries:
        if entry.fingerprint in seen_fps:
            raise BaselineIncompatibleError(
                f"Baseline contains duplicate fingerprint: {entry.fingerprint}"
            )
        seen_fps.add(entry.fingerprint)

        # 3. Mandatory reason verification for blocker/high entries
        if entry.impact == "blocker" or entry.confidence in ("high", "confirmed"):
            if not entry.reason or not entry.reason.strip():
                raise BaselineIncompatibleError(
                    f"Baseline entry '{entry.fingerprint}' (rule '{entry.rule_id}') is blocker/high but missing required waiver reason."
                )

    # 4. Config fingerprint compatibility
    if current_config_fingerprint and baseline.config_fingerprint:
        if baseline.config_fingerprint != current_config_fingerprint:
            raise BaselineIncompatibleError(
                "Baseline config fingerprint mismatch. Cannot apply baseline under differing migration configurations."
            )

    # 5. Active rule-set compatibility
    if current_rule_set_fingerprint and baseline.rule_set_fingerprint:
        if baseline.rule_set_fingerprint != current_rule_set_fingerprint:
            raise BaselineIncompatibleError(
                "Baseline active rule-set fingerprint mismatch. Cannot apply baseline under differing production rules."
            )

    return baseline


def apply_baseline(
    report: MigrationReport,
    baseline: BaselineFile,
    baseline_path: str = "",
) -> MigrationReport:
    """
    Apply validated baseline waivers to report findings.
    Waived findings remain recorded in the report with status WAIVED.
    """
    waiver_map = {e.fingerprint: e for e in baseline.entries}
    applied_count = 0

    for f in report.findings:
        if f.fingerprint in waiver_map:
            entry = waiver_map[f.fingerprint]
            f.status = FindingStatus.WAIVED
            f.metadata["waiver_reason"] = entry.reason
            applied_count += 1

    report.baseline_info = {
        "file_path": str(baseline_path),
        "total_waivers_in_baseline": len(baseline.entries),
        "waivers_applied": applied_count,
        "source_version": baseline.source_version,
        "target_version": baseline.target_version,
    }

    report.sort_findings()
    report.compute_summary()
    return report
