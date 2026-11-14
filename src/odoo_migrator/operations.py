"""Structured operations shared by the terminal and local web adapters.

Call from the caller's working directory (web operations run in a child process).
No UI dependencies and no parsing of terminal output.
"""
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable
import difflib
import uuid

from .analysis import run_migration_scan, build_project_context, resolve_configured_target_index
from .baseline import apply_baseline, create_baseline, load_and_validate_baseline
from .config import load_config, merge_cli_overrides
from .discovery.addons import discover_addons
from .domain.enums import Confidence, FindingStatus, Impact, FixPolicy, FixRisk
from .domain.report import MigrationReport
from .doctor import run_doctor
from .fixers import FixEngine, FixStatus
from .fixers.registry import SAFE_FIX_ALLOWLIST
from .fixers.models import FixAccounting, FixResult, compute_source_digest
from .fixers.atomic import atomic_write_text
from .fixers.git import check_git_clean, _is_readonly_reference_tree
from .reporting.json_report import read_json_report, write_json_report, is_protected_reference_tree
from .rules import build_starter_evaluator_registry, get_starter_rule_registry
from .rules.engine import RuleEngine
from .rules.registry import compute_rule_set_fingerprint
from .scanners import ScannerOrchestrator
from .target_index.builder import build_target_index
from .target_index.cache import get_target_index_fingerprint, load_index_cache
from .validation import check_idempotence, validate_project_syntax


def default_index_cache_path(cfg, options: dict[str, Any] | None = None) -> Path:
    """Keep the default index cache beside the selected project's config file."""
    config_path = (options or {}).get("config")
    project_root = Path(config_path).resolve().parent if config_path else Path.cwd()
    return project_root / ".odoo-migrator" / "cache" / f"target-v{cfg.migration.to_version}-index.json"


def compute_scan_exit_code(report: MigrationReport, fail_on: str = "confirmed") -> int:
    active = [f for f in report.findings if f.status != FindingStatus.WAIVED]
    if any(f.impact == Impact.BLOCKER and f.confidence == Confidence.CONFIRMED for f in active):
        return 2
    if fail_on == "review" and active:
        return 1
    if fail_on == "high" and any(f.confidence in (Confidence.HIGH, Confidence.CONFIRMED) for f in active):
        return 1
    return 0


def scan(cfg, options):
    report, discovery = run_migration_scan(cfg, cache_path=options.get("cache_path") or default_index_cache_path(cfg, options))
    if options.get("baseline"):
        baseline = load_and_validate_baseline(
            Path(options["baseline"]), cfg.migration.from_version, cfg.migration.to_version,
            report.config_fingerprint, report.rule_set_fingerprint,
        )
        report = apply_baseline(report, baseline, baseline_path=options["baseline"])
    return report, discovery


def prepare_fixes(cfg, options):
    from odoo_migrator.reporting.json_report import register_protected_tree

    register_protected_tree(cfg.target.community_path)
    register_protected_tree(cfg.target.enterprise_path)
    target = options.get("target_path")
    targets = [Path(target).resolve()] if target else [
        Path(p).resolve() for p in (cfg.project.addons_paths if options.get("config") or options.get("addons_paths") else ["."])
    ]
    for path in targets:
        if not path.exists():
            raise ValueError(f"Target path does not exist: {path}")
        if is_protected_reference_tree(path) or _is_readonly_reference_tree(path):
            raise ValueError("Target is inside a protected reference tree")
    rules = get_starter_rule_registry()
    index = resolve_configured_target_index(cfg, options.get("cache_path") or default_index_cache_path(cfg, options))
    observations = []
    scanner = ScannerOrchestrator()
    for path in targets:
        obs, _ = scanner.scan_path(path, absolute_paths=True, scan_config=cfg.scan)
        observations.extend(obs)
    context = build_project_context(None, observations)
    findings = RuleEngine(rules, evaluators=build_starter_evaluator_registry()).evaluate(
        observations, index, source_version=cfg.migration.from_version,
        target_version=cfg.migration.to_version, project_context=context,
    )
    files = {str(Path(p).resolve()) for p in options.get("files", [])}
    selected_rules = set(options.get("rules", []))
    unknown = selected_rules - {r.rule_id for r in rules.active(cfg.migration.from_version, cfg.migration.to_version)}
    if unknown:
        raise ValueError(f"Unknown or inactive rules: {', '.join(sorted(unknown))}")
    findings = [f for f in findings if (not files or str(Path(f.file_path).resolve()) in files)
                and (not selected_rules or f.rule_id in selected_rules)]
    engine = FixEngine(rule_registry=rules, target_index=index, project_context=context)
    # Rescans must use this migration's versions, not fixed 16 -> 19 defaults.
    engine.source_version, engine.target_version = cfg.migration.from_version, cfg.migration.to_version
    return engine, findings


def fix_operation(cfg, options, progress: Callable[[dict], None] | None = None):
    """Simulate in execution order, then commit the exact validated file candidates."""
    engine, findings = prepare_fixes(cfg, options)
    originals, candidates, results = {}, {}, []
    ordered_findings = sorted(findings, key=lambda f: (f.file_path, -f.start_line, f.rule_id, f.fingerprint))
    total_files = len({f.file_path for f in ordered_findings})
    processed_files = 0
    current_path = None
    if progress:
        progress({"phase": "Preparing preview", "processed": 0, "total": total_files})
    for f in ordered_findings:
        path = f.file_path
        if current_path is not None and path != current_path:
            processed_files += 1
            if progress:
                progress({"phase": "Preparing preview", "processed": processed_files, "total": total_files, "current_file": current_path})
        current_path = path
        if path not in originals:
            with Path(path).open(encoding="utf-8", newline="") as stream:
                originals[path] = stream.read()
            candidates[path] = originals[path]
        result, plan = engine.propose(f, original_content=candidates[path])
        results.append(result)
        if plan:
            candidates[path] = plan.apply_in_memory(candidates[path])
    if current_path is not None:
        processed_files += 1
        if progress:
            progress({"phase": "Preparing preview", "processed": processed_files, "total": total_files, "current_file": current_path})
    diffs = []
    for path, before in originals.items():
        after = candidates[path]
        if before != after:
            diffs.append({
                "file_path": path, "original_digest": compute_source_digest(before),
                "before": before, "after": after,
                "diff": "".join(difflib.unified_diff(
                    before.splitlines(keepends=True), after.splitlines(keepends=True),
                    fromfile=f"a/{path}", tofile=f"b/{path}")),
            })
    accounting = FixAccounting(findings_detected=len(findings))
    if options.get("safe"):
        if progress:
            progress({"phase": "Applying fixes", "processed": 0, "total": len(diffs)})
        accepted_paths = {}
        # Check every Git root before our first write makes the worktree dirty.
        for item in diffs:
            path = item["file_path"]
            accepted_paths[path] = check_git_clean(path, allow_dirty=options.get("allow_dirty", False))
        for index, item in enumerate(diffs, start=1):
            path = item["file_path"]
            clean, reason = accepted_paths[path]
            status = FixStatus.APPLIED
            try:
                if not clean:
                    status = FixStatus.SKIPPED_UNSAFE
                elif compute_source_digest(Path(path).read_bytes()) != item["original_digest"]:
                    status, reason = FixStatus.SKIPPED_STALE, "Source changed since preview; generate a new preview."
                elif is_protected_reference_tree(Path(path)) or _is_readonly_reference_tree(path):
                    status, reason = FixStatus.SKIPPED_UNSAFE, "Protected reference tree."
                else:
                    if options.get("backup_dir"):
                        backup = Path(options["backup_dir"]).resolve()
                        if is_protected_reference_tree(backup):
                            raise ValueError("Backup directory is a protected reference tree")
                        # Preserve unique source identity; never overwrite a previous backup.
                        name = uuid.uuid4().hex + "-" + Path(path).name + ".orig"
                        backup.mkdir(parents=True, exist_ok=True)
                        with (backup / name).open("xb") as stream:
                            stream.write(item["before"].encode("utf-8"))
                    atomic_write_text(path, item["after"])
                    reason = "Safely applied the reviewed, validated file candidate."
            except Exception as exc:
                status, reason = FixStatus.FAILED_WRITE, str(exc)
            results = [
                FixResult(r.rule_id, r.file_path, status, reason,
                          changed=status == FixStatus.APPLIED, finding_id=r.finding_id,
                          original_digest=r.original_digest, diff=r.diff)
                if r.file_path == path and r.status == FixStatus.APPLIED else r for r in results
            ]
            if progress:
                progress({"phase": "Applying fixes", "processed": index, "total": len(diffs), "current_file": path})
        for result in results:
            accounting.record(result)
    else:
        accounting.patches_proposed = sum(r.status == FixStatus.APPLIED for r in results)
        accounting.patches_validated = accounting.patches_proposed
        candidate_ids = {
            f.id for f in findings
            if f.fix_policy is FixPolicy.SAFE_AUTO
            and f.fix_risk is FixRisk.MECHANICAL
            and f.rule_id in SAFE_FIX_ALLOWLIST
        }
        accounting.skipped_candidates = sum(
            r.finding_id in candidate_ids
            and r.status in (FixStatus.SKIPPED_STALE, FixStatus.SKIPPED_AMBIGUOUS, FixStatus.SKIPPED_ALREADY_FIXED)
            for r in results
        )
    failed = any(r.status in (FixStatus.FAILED_WRITE, FixStatus.FAILED_VALIDATION) for r in results)
    return {"exit_code": 4 if failed else 0, "results": [r.to_dict() for r in results],
            "accounting": accounting.to_dict(), "diffs": diffs}


def execute(command: str, options: dict[str, Any], progress: Callable[[dict], None] | None = None) -> dict:
    """Return operation data and the existing CLI exit-code contract."""
    if command == "doctor":
        report = run_doctor(options.get("config"), cli_overrides=options)
        return {"exit_code": 0 if report.is_healthy else 3, **report.to_dict()}
    if command == "report":
        path = options.get("input_file") or load_config(options.get("config")).output.json_report
        report = MigrationReport.from_dict(read_json_report(Path(path)))
        return {"exit_code": 0, "report": report.to_dict()}
    if command == "explain":
        rule = get_starter_rule_registry().get(options["rule_id"])
        if rule is None:
            return {"exit_code": 1, "error": f"Unknown rule ID: {options['rule_id']}"}
        return {"exit_code": 0, "rule": asdict(rule)}
    cfg = merge_cli_overrides(load_config(options.get("config")), options)
    if command == "scan":
        report, _ = scan(cfg, options)
        output = options.get("output_file") or cfg.output.json_report
        if output:
            path = Path(output)
            if not path.is_absolute() and cfg.project.addons_paths:
                path = Path(cfg.project.addons_paths[0]).resolve() / path
            write_json_report(report, path)
        return {"exit_code": compute_scan_exit_code(report, options.get("fail_on", "confirmed")),
                "report": report.to_dict()}
    if command == "fix":
        return fix_operation(cfg, options, progress)
    if command == "index":
        community = Path(cfg.target.community_path).resolve()
        if not cfg.target.community_path or not community.is_dir():
            raise ValueError("Target community path not configured or does not exist.")
        enterprise = Path(cfg.target.enterprise_path).resolve() if cfg.target.enterprise_path else None
        if enterprise and not enterprise.is_dir():
            enterprise = None
        cache = Path(options.get("cache_path") or default_index_cache_path(cfg, options))
        if cache.exists() and cache.is_dir():
            cache = cache / f"target-v{cfg.migration.to_version}-index.json"
        if is_protected_reference_tree(cache.resolve()):
            raise ValueError("Cache path is inside a protected reference tree")
        index = build_target_index(community_root=community, enterprise_root=enterprise,
                                   cache_path=cache, force_rebuild=options.get("force", False),
                                   is_complete_target=True,
                                   target_version=cfg.migration.to_version)
        fingerprint, coverage = get_target_index_fingerprint(index.data)
        return {"exit_code": 0, "summary": {
            "Community modules indexed": sum(m.origin.value == "community" for m in index.modules.values()),
            "Enterprise modules indexed": sum(m.origin.value == "enterprise" for m in index.modules.values()),
            "Models": len(index.models), "Fields": sum(len(v) for v in index.data.fields.values()),
            "Methods": sum(len(v) for v in index.data.methods.values()), "Views": len(index.views),
            "XML IDs": len(index.xmlids), "Assets": len(index.data.assets), "Cache": str(cache)},
            "fingerprint": fingerprint, "coverage": coverage, "diagnostics": [d.to_dict() if hasattr(d, "to_dict") else str(d) for d in index.diagnostics]}
    if command == "validate":
        discovery = discover_addons(cfg.project.addons_paths)
        if discovery.conflicts:
            raise ValueError(f"Duplicate module names discovered: {', '.join(discovery.conflicts)}")
        if options.get("idempotence"):
            report, discovery = run_migration_scan(cfg, cache_path=options.get("cache_path") or default_index_cache_path(cfg, options))
            issues = check_idempotence(report.findings, cfg.project.addons_paths,
                                      module_roots={m.name: m.path for m in discovery.modules.values()})
            return {"exit_code": 4 if issues else 0, "passed": not issues,
                    "issues": [i.to_dict() for i in issues], "summary": {"remaining_safe_fixes": len(issues)}}
        if cfg.target.community_path:
            cache_path = Path(options.get("cache_path") or default_index_cache_path(cfg, options))
            data = load_index_cache(cache_path)
            if data is None or data.metadata.target_version != cfg.migration.to_version or get_target_index_fingerprint(data)[1] == "unknown":
                raise ValueError("Target index unavailable or incompatible. Run 'odoo-migrator index --force'.")
        report = validate_project_syntax(list(discovery.modules.values()))
        return {"exit_code": 0 if report.passed else 4, **report.to_dict()}
    if command == "baseline":
        report, _ = run_migration_scan(cfg, cache_path=options.get("cache_path") or default_index_cache_path(cfg, options))
        baseline = create_baseline(report.findings, options.get("output") or ".odoo-migrator/baseline.json",
                                   cfg.migration.from_version, cfg.migration.to_version,
                                   config_fingerprint=report.config_fingerprint,
                                   rule_set_fingerprint=report.rule_set_fingerprint,
                                   reason=options.get("reason", ""), force=options.get("force", False))
        return {"exit_code": 0, "baseline": baseline.to_dict()}
    raise ValueError(f"Unknown operation: {command}")


def compare_reports(before: dict, after: dict) -> dict:
    reasons = []
    for key in ("migration", "config_fingerprint", "rule_set_fingerprint", "target_index_fingerprint"):
        if not before.get(key) or not after.get(key):
            reasons.append(f"Missing {key}")
        elif before[key] != after[key]:
            reasons.append(f"Different {key}")
    if reasons:
        return {"compatible": False, "reasons": reasons}
    left = {f["fingerprint"]: f for f in before["findings"]}
    right = {f["fingerprint"]: f for f in after["findings"]}
    shared = left.keys() & right.keys()
    return {"compatible": True, "reasons": [],
            "new": [right[k] for k in sorted(right.keys() - left.keys())],
            "resolved": [left[k] for k in sorted(left.keys() - right.keys())],
            "persistent": [right[k] for k in sorted(shared)],
            "waiver_changes": [{"before": left[k], "after": right[k]} for k in sorted(shared)
                               if (left[k]["status"] == "waived") != (right[k]["status"] == "waived")]}
