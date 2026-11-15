"""Classifies Odoo runtime installation failures against static `MigrationReport` findings.

Distinguishes:
1. `COVERED_SAFE_AUTO`: Matches an active `SAFE_AUTO` finding (indicates fixer/rescan issue).
2. `COVERED_MANUAL_FINDING`: Matches a detected `FixPolicy.MANUAL` finding.
3. `STATIC_DETECTION_GAP`: Deterministic version-upgrade breakage missed by static rules
   (scaffolds a sanitized candidate incident bundle).
4. `AMBIGUOUS_BUSINESS_DECISION`: Semantic/architectural blocker requiring human choice.
5. `EXTERNAL_OR_RUNTIME_BLOCKER`: Missing pip dependency, runtime data/SQL error, or environment issue.
"""

from dataclasses import dataclass, field
from enum import StrEnum
import json
from pathlib import Path
import re
from typing import Any

from odoo_migrator.domain.enums import FixPolicy
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport

from .log_parser import RuntimeFailureEvent


class FailureClassificationCategory(StrEnum):
    COVERED_SAFE_AUTO = "covered_safe_auto"
    COVERED_MANUAL_FINDING = "covered_manual_finding"
    STATIC_DETECTION_GAP = "static_detection_gap"
    AMBIGUOUS_BUSINESS_DECISION = "ambiguous_business_decision"
    EXTERNAL_OR_RUNTIME_BLOCKER = "external_or_runtime_blocker"


STATICALLY_DETECTABLE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Invalid view.*tree", re.IGNORECASE),
    re.compile(r"Element '<tree>' cannot be located", re.IGNORECASE),
    re.compile(r"Element .* cannot be located in parent view", re.IGNORECASE),
    re.compile(r"View inheritance may not use attribute", re.IGNORECASE),
    re.compile(r"Nonya|attrs|states.*no longer supported", re.IGNORECASE),
    re.compile(r"unexpected keyword argument 'select'", re.IGNORECASE),
    re.compile(r"got an unexpected keyword argument", re.IGNORECASE),
    re.compile(r"has no attribute '(?:one|multi)'", re.IGNORECASE),
    re.compile(r"AttributeError:.*has no attribute", re.IGNORECASE),
    re.compile(r"No module named 'odoo\.osv'", re.IGNORECASE),
    re.compile(r"External ID not found in the system:\s*([a-zA-Z0-9_.]+)", re.IGNORECASE),
    re.compile(r"Field\s+[`'\"]([a-zA-Z0-9_]+)[`'\"]\s+does not exist in model", re.IGNORECASE),
    re.compile(r"Model\s+[`'\"]([a-zA-Z0-9_.]+)[`'\"]\s+does not exist", re.IGNORECASE),
    re.compile(r"TypeError:.*create\(\)\s+takes", re.IGNORECASE),
)

AMBIGUOUS_BUSINESS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"KeyError:\s*['\"](?:pos\.config|pos\.order|pos\.session|stock\.valuation\.layer)['\"]"),
    re.compile(r"Model\s+['\"](?:account\.analytic\.default|hr\.contract)['\"]"),
)

EXTERNAL_ENV_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ModuleNotFoundError:\s+No module named\s+['\"](?!odoo)([a-zA-Z0-9_]+)['\"]"),
    re.compile(r"Unable to install module.*because an external dependency is not met"),
)


@dataclass
class ClassifiedFailure:
    """Result of classifying a single `RuntimeFailureEvent`."""

    event: RuntimeFailureEvent
    category: FailureClassificationCategory
    rationale: str
    matched_finding_fingerprints: list[str] = field(default_factory=list)
    matched_rule_ids: list[str] = field(default_factory=list)
    candidate_incident_dir: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "event": self.event.to_dict(),
            "category": str(self.category.value),
            "rationale": self.rationale,
            "matched_finding_fingerprints": list(self.matched_finding_fingerprints),
            "matched_rule_ids": list(self.matched_rule_ids),
            "candidate_incident_dir": self.candidate_incident_dir,
        }


def _match_findings_to_event(
    event: RuntimeFailureEvent,
    findings: list[Finding],
) -> list[Finding]:
    matched: list[Finding] = []
    for f in findings:
        f_mod = (
            str((f.metadata or {}).get("module") or (f.target_context or {}).get("source_provider") or "")
            or (f.file_path.split("/")[0] if "/" in f.file_path else "")
        )
        f_rel_file = (
            f"{f_mod}/{f.file_path}"
            if f_mod and not f.file_path.startswith(f"{f_mod}/")
            else f.file_path
        )
        if event.relative_file and (f.file_path == event.relative_file or f_rel_file == event.relative_file):
            if event.line_number == 0 or abs(f.start_line - event.line_number) <= 25:
                matched.append(f)
                continue
        if event.module and f_mod == event.module:
            # Match by symbol mentioned in finding message and runtime error message
            if f.file_path.endswith("__manifest__.py") and (
                "KeyError" in event.exception_type or "Model" in event.message or "module" in event.message
            ):
                matched.append(f)
    return matched


def classify_runtime_failure(
    event: RuntimeFailureEvent,
    report: MigrationReport,
) -> ClassifiedFailure:
    """Classify a runtime failure event against static findings and known error signatures."""
    matched = _match_findings_to_event(event, report.findings)
    if matched:
        safe_matches = [f for f in matched if f.fix_policy is FixPolicy.SAFE_AUTO]
        if safe_matches:
            return ClassifiedFailure(
                event=event,
                category=FailureClassificationCategory.COVERED_SAFE_AUTO,
                rationale="Failure location matches an active SAFE_AUTO finding.",
                matched_finding_fingerprints=[f.fingerprint for f in safe_matches],
                matched_rule_ids=sorted({f.rule_id for f in safe_matches}),
            )
        return ClassifiedFailure(
            event=event,
            category=FailureClassificationCategory.COVERED_MANUAL_FINDING,
            rationale="Failure matches an already-detected MANUAL migration finding.",
            matched_finding_fingerprints=[f.fingerprint for f in matched],
            matched_rule_ids=sorted({f.rule_id for f in matched}),
        )

    combined_text = f"{event.exception_type}: {event.message}\n{event.sanitized_traceback}"

    for pat in EXTERNAL_ENV_PATTERNS:
        if pat.search(combined_text):
            return ClassifiedFailure(
                event=event,
                category=FailureClassificationCategory.EXTERNAL_OR_RUNTIME_BLOCKER,
                rationale="Missing third-party Python/system dependency outside Odoo addons.",
            )

    for pat in AMBIGUOUS_BUSINESS_PATTERNS:
        if pat.search(combined_text):
            return ClassifiedFailure(
                event=event,
                category=FailureClassificationCategory.AMBIGUOUS_BUSINESS_DECISION,
                rationale=(
                    "References an optional or removed business domain model requiring "
                    "human architectural decision (e.g. adding heavy dependency vs refactoring)."
                ),
            )

    for pat in STATICALLY_DETECTABLE_PATTERNS:
        if pat.search(combined_text):
            return ClassifiedFailure(
                event=event,
                category=FailureClassificationCategory.STATIC_DETECTION_GAP,
                rationale=(
                    "Deterministic Odoo version-upgrade failure missed by current static rules; "
                    "eligible for new incident + generic rule."
                ),
            )

    if event.relative_file.endswith(".xml") and "ParseError" in event.exception_type:
        return ClassifiedFailure(
            event=event,
            category=FailureClassificationCategory.STATIC_DETECTION_GAP,
            rationale="XML view/record ParseError in custom addon missed by static XML rules.",
        )

    if event.phase in {"at_install", "post_install"}:
        mod_manual = [
            f
            for f in report.findings
            if f.fix_policy is FixPolicy.MANUAL
            and event.module
            and f.file_path.startswith(f"{event.module}/")
        ]
        if mod_manual:
            return ClassifiedFailure(
                event=event,
                category=FailureClassificationCategory.COVERED_MANUAL_FINDING,
                rationale=(
                    f"Odoo {event.phase} test failure in module '{event.module}' with active "
                    "FixPolicy.MANUAL migration findings."
                ),
                matched_finding_fingerprints=[f.fingerprint for f in mod_manual],
                matched_rule_ids=sorted({f.rule_id for f in mod_manual}),
            )
        return ClassifiedFailure(
            event=event,
            category=FailureClassificationCategory.STATIC_DETECTION_GAP,
            rationale=(
                f"Odoo {event.phase} module test failure ({event.test_case or event.exception_type}); "
                "diagnose for missed generic compatibility rule or working-copy manual intervention."
            ),
        )

    return ClassifiedFailure(
        event=event,
        category=FailureClassificationCategory.EXTERNAL_OR_RUNTIME_BLOCKER,
        rationale="Runtime execution error not provable purely from static AST/XML structure.",
    )


def scaffold_candidate_incident(
    classified: ClassifiedFailure,
    campaign_dir: str | Path,
    working_addons_dir: str | Path,
    source_version: int = 16,
    target_version: int = 19,
) -> Path:
    """Create a sanitized candidate incident bundle in `<campaign_dir>/candidate_incidents/`."""
    event = classified.event
    slug = re.sub(r"[^a-z0-9_]", "_", f"{event.module}_{event.exception_type}".lower()).strip("_")[:32]
    inc_id = f"inc_cand_{event.failure_signature[:8]}_{slug}"
    inc_dir = Path(campaign_dir).resolve() / "candidate_incidents" / inc_id
    before_dir = inc_dir / "before"
    after_dir = inc_dir / "after"
    before_dir.mkdir(parents=True, exist_ok=True)
    after_dir.mkdir(parents=True, exist_ok=True)

    (inc_dir / "error.txt").write_text(event.sanitized_traceback + "\n", encoding="utf-8")

    # Copy minimal reproduction file(s) from working_addons_dir if available
    w_root = Path(working_addons_dir).resolve()
    manifest_copied = False
    if event.relative_file:
        src_file = w_root / event.relative_file
        if src_file.is_file():
            rel_parts = Path(event.relative_file).parts
            rel_inside_mod = Path(*rel_parts[1:]) if len(rel_parts) > 1 else Path(src_file.name)
            dst_before = before_dir / rel_inside_mod
            dst_before.parent.mkdir(parents=True, exist_ok=True)
            dst_before.write_bytes(src_file.read_bytes())
            if rel_inside_mod.name == "__manifest__.py":
                manifest_copied = True

    if not manifest_copied:
        minimal_manifest = (
            "{\n"
            '    "name": "Synthetic Incident Repro",\n'
            f'    "version": "{source_version}.0.1.0.0",\n'
            '    "depends": ["base"],\n'
            "}\n"
        )
        (before_dir / "__manifest__.py").write_text(minimal_manifest, encoding="utf-8")
        (after_dir / "__manifest__.py").write_text(minimal_manifest, encoding="utf-8")

    metadata_toml = "\n".join(
        [
            f"id = {json.dumps(inc_id)}",
            'provenance = "MINIMIZED_FROM_REAL_INCIDENT"',
            'capability = "CANDIDATE_INCIDENT_ONLY"',
            f"source_version = {int(source_version)}",
            f"target_version = {int(target_version)}",
            f"kind = {json.dumps(event.exception_type)}",
            f"root_cause = {json.dumps(event.message[:200])}",
            "verified_on_real_upgrade = true",
            "expected_findings = []",
            "expected_non_findings = []",
            "expected_safe_fix = false",
            'error_provenance = "campaign_runtime"',
            f"notes = {json.dumps(classified.rationale)}",
            "",
        ]
    )
    (inc_dir / "metadata.toml").write_text(metadata_toml, encoding="utf-8")
    classified.candidate_incident_dir = str(inc_dir)
    return inc_dir
