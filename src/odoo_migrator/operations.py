"""Structured operations shared by the terminal and local web adapters.

Call from the caller's working directory (web operations run in a child process).
No UI dependencies and no parsing of terminal output.
"""
from dataclasses import asdict, replace as _dc_replace
from pathlib import Path
import re
import subprocess
from typing import Any, Callable
import difflib
import uuid

from .analysis import (
    get_tool_version,
    run_migration_scan,
    build_project_context,
    resolve_configured_target_index,
    _compute_unloaded_files,
    _annotate_unloaded_findings,
)
from .baseline import apply_baseline, create_baseline, load_and_validate_baseline
from .config import compute_config_fingerprint, load_config, merge_cli_overrides
from .discovery.addons import discover_addons
from .domain.enums import Confidence, FindingStatus, Impact, FixPolicy, FixRisk
from .domain.report import MigrationReport
from .doctor import run_doctor
from .fixers import FixEngine, FixStatus
from .fixers.registry import SAFE_FIX_ALLOWLIST
from .fixers.models import FixAccounting, FixResult, compute_source_digest
from .fixers.atomic import atomic_write_text
from .fixers.git import (
    _is_readonly_reference_tree,
    check_git_clean,
    find_git_root,
    subprocess_no_window_kwargs,
)
from .reporting.json_report import read_json_report, write_json_report, is_protected_reference_tree
from .rules import build_starter_evaluator_registry, get_starter_rule_registry
from .rules.engine import RuleEngine
from .rules.registry import compute_rule_set_fingerprint
from .scanners import ScannerOrchestrator
from .target_index.builder import build_target_index
from .target_index.cache import get_target_index_fingerprint, load_index_cache
from .validation import check_idempotence, validate_project_syntax


def default_index_cache_path(cfg, options: dict[str, Any] | None = None) -> Path:
    """Keep the default index cache inside the project's .odoo-migrator directory."""
    config_path = (options or {}).get("config")
    cfg_parent = Path(config_path).resolve().parent if config_path else Path.cwd()
    migrator_dir = cfg_parent if cfg_parent.name == ".odoo-migrator" else cfg_parent / ".odoo-migrator"
    return migrator_dir / "cache" / f"target-v{cfg.migration.to_version}-index.json"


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
    report, discovery = run_migration_scan(
        cfg,
        target_index=options.get("target_index"),
        cache_path=options.get("cache_path") or default_index_cache_path(cfg, options),
    )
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
    index = (
        options.get("target_index")
        if options.get("target_index") is not None
        else resolve_configured_target_index(cfg, options.get("cache_path") or default_index_cache_path(cfg, options))
    )
    observations = []
    scanner = ScannerOrchestrator()
    for path in targets:
        obs, _ = scanner.scan_path(path, absolute_paths=True, scan_config=cfg.scan)
        observations.extend(obs)
    dir_targets = [p for p in targets if p.is_dir()]
    discovery = discover_addons(dir_targets) if dir_targets else None
    context = build_project_context(discovery, observations)
    unloaded_by_mod: dict[str, set[str]] = (
        {mod.name: _compute_unloaded_files(mod) for mod in discovery.modules.values()}
        if discovery is not None
        else {}
    )
    context["unloaded_files"] = unloaded_by_mod
    findings = RuleEngine(rules, evaluators=build_starter_evaluator_registry()).evaluate(
        observations, index, source_version=cfg.migration.from_version,
        target_version=cfg.migration.to_version, project_context=context,
    )
    if discovery is not None:
        _annotate_unloaded_findings(findings, discovery, unloaded_by_mod=unloaded_by_mod)
    if options.get("baseline"):
        active_rules = rules.active(cfg.migration.from_version, cfg.migration.to_version)
        baseline = load_and_validate_baseline(
            Path(options["baseline"]),
            cfg.migration.from_version,
            cfg.migration.to_version,
            None,
            compute_rule_set_fingerprint(active_rules),
        )
        waived_fps = {e.fingerprint for e in baseline.entries}
        findings = [f for f in findings if f.fingerprint not in waived_fps]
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


_GIT_BRANCH_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
_MAX_FIX_PASSES = 4


def _checkout_git_branch(branch_name: str, working_dir: Path) -> None:
    """Validate and switch to (or create) `branch_name` at the enclosing Git root before applying fixes."""
    clean_name = branch_name.strip()
    if (
        not _GIT_BRANCH_NAME_RE.match(clean_name)
        or ".." in clean_name
        or clean_name.endswith(("/", ".lock"))
    ):
        raise ValueError(f"Invalid Git branch name: '{branch_name}'")
    git_root = find_git_root(working_dir) or (working_dir if working_dir.is_dir() else working_dir.parent)
    kw = subprocess_no_window_kwargs()

    head_proc = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=str(git_root),
        capture_output=True,
        text=True,
        check=False,
        **kw,
    )
    if head_proc.returncode == 0 and head_proc.stdout.strip() == clean_name:
        return

    exists_proc = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{clean_name}"],
        cwd=str(git_root),
        capture_output=True,
        text=True,
        check=False,
        **kw,
    )
    cmd = ["git", "checkout", clean_name] if exists_proc.returncode == 0 else ["git", "checkout", "-b", clean_name]
    proc = subprocess.run(
        cmd,
        cwd=str(git_root),
        capture_output=True,
        text=True,
        check=False,
        **kw,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise ValueError(f"Could not switch to Git branch '{clean_name}': {detail}")


def _apply_prepared_fixes(
    cfg,
    options,
    engine: FixEngine,
    findings: list[Any],
    progress: Callable[[dict], None] | None = None,
    expected_diffs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run in-memory patch simulation, optional multi-pass convergence, and safe atomic writes."""
    originals, candidates, results = {}, {}, []
    ordered_findings = sorted(findings, key=lambda f: (f.file_path, -f.start_line, f.rule_id, f.fingerprint))
    total_files = len({f.file_path for f in ordered_findings})
    processed_files = 0
    current_path = None
    file_seed_finding: dict[str, Any] = {}
    if progress:
        progress({"phase": "Preparing preview", "processed": 0, "total": total_files})
    changed_in_pass: set[str] = set()
    for f in ordered_findings:
        path = f.file_path
        file_seed_finding.setdefault(path, f)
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
            changed_in_pass.add(path)
    if current_path is not None:
        processed_files += 1
        if progress:
            progress({"phase": "Preparing preview", "processed": processed_files, "total": total_files, "current_file": current_path})

    if options.get("multi_pass") and changed_in_pass:
        selected_rules = set(options.get("rules", []))
        waived_fps: set[str] = set()
        if options.get("baseline"):
            active_rules = engine.rules.active(cfg.migration.from_version, cfg.migration.to_version)
            baseline = load_and_validate_baseline(
                Path(options["baseline"]),
                cfg.migration.from_version,
                cfg.migration.to_version,
                None,
                compute_rule_set_fingerprint(active_rules),
            )
            waived_fps = {e.fingerprint for e in baseline.entries}
        for _pass_no in range(2, _MAX_FIX_PASSES + 1):
            next_changed: set[str] = set()
            for path in sorted(changed_in_pass):
                seed = file_seed_finding.get(path)
                if seed is None:
                    continue
                rescanned = [
                    nf for nf in engine._scan_findings_for_text(seed, candidates[path], only_rule_ids=selected_rules or None)
                    if nf.fingerprint not in waived_fps
                    and (not selected_rules or nf.rule_id in selected_rules)
                    and nf.fix_policy is FixPolicy.SAFE_AUTO
                    and nf.fix_risk is FixRisk.MECHANICAL
                    and nf.rule_id in SAFE_FIX_ALLOWLIST
                ]
                rescanned.sort(key=lambda item: (-item.start_line, item.rule_id, item.fingerprint))
                for nf in rescanned:
                    res, plan = engine.propose(nf, original_content=candidates[path])
                    if plan:
                        results.append(res)
                        candidates[path] = plan.apply_in_memory(candidates[path])
                        next_changed.add(path)
            if not next_changed:
                break
            changed_in_pass = next_changed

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
    rolled_back_on_error = False
    written_paths: list[str] = []
    if options.get("safe"):
        if expected_diffs is not None and diffs != expected_diffs:
            raise ValueError("Fix candidates changed. Generate a new preview.")
        if progress:
            progress({"phase": "Applying fixes", "processed": 0, "total": len(diffs)})
        accepted_paths = {}
        git_clean_cache: dict[Path, tuple[bool, str]] = {}
        # Check every Git root once before our first write makes the worktree dirty.
        for item in diffs:
            path = item["file_path"]
            accepted_paths[path] = check_git_clean(
                path,
                allow_dirty=options.get("allow_dirty", False),
                clean_cache=git_clean_cache,
            )
        if options.get("git_branch") and diffs and all(ok for ok, _ in accepted_paths.values()):
            branch_cwd = Path(diffs[0]["file_path"]).resolve().parent
            _checkout_git_branch(str(options["git_branch"]), branch_cwd)

        written_originals: list[tuple[str, str]] = []
        write_failed = False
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
                    written_originals.append((path, item["before"]))
                    written_paths.append(path)
                    reason = "Safely applied the reviewed, validated file candidate."
            except Exception as exc:
                status, reason = FixStatus.FAILED_WRITE, str(exc)
                write_failed = True
            results = [
                FixResult(r.rule_id, r.file_path, status, reason,
                          changed=status == FixStatus.APPLIED, finding_id=r.finding_id,
                          original_digest=r.original_digest, diff=r.diff)
                if r.file_path == path and r.status == FixStatus.APPLIED else r for r in results
            ]
            if progress:
                progress({"phase": "Applying fixes", "processed": index, "total": len(diffs), "current_file": path})
        if write_failed and options.get("atomic_rollback") and written_originals:
            rolled_paths: set[str] = set()
            for w_path, w_before in reversed(written_originals):
                try:
                    atomic_write_text(w_path, w_before)
                    rolled_paths.add(w_path)
                except OSError:
                    pass
            written_paths = [p for p in written_paths if p not in rolled_paths]
            results = [
                FixResult(
                    r.rule_id,
                    r.file_path,
                    FixStatus.SKIPPED_UNSAFE,
                    "Rolled back automatically after batch write failure.",
                    changed=False,
                    finding_id=r.finding_id,
                    original_digest=r.original_digest,
                    diff=r.diff,
                )
                if r.file_path in rolled_paths and r.status == FixStatus.APPLIED
                else r
                for r in results
            ]
            rolled_back_on_error = True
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
    if not options.get("safe") and diffs:
        # In preview mode, partial validation failures should not block applying valid diffs.
        failed = False
    payload: dict[str, Any] = {
        "exit_code": 4 if failed else 0,
        "results": [r.to_dict() for r in results],
        "accounting": accounting.to_dict(),
        "diffs": diffs,
        "written_paths": written_paths,
    }
    if rolled_back_on_error:
        payload["rolled_back_on_error"] = True
    return payload


def fix_operation(
    cfg,
    options,
    progress: Callable[[dict], None] | None = None,
    expected_diffs: list[dict[str, Any]] | None = None,
):
    """Simulate in execution order (with optional multi-pass convergence), then commit validated file candidates."""
    engine, findings = prepare_fixes(cfg, options)
    return _apply_prepared_fixes(cfg, options, engine, findings, progress=progress, expected_diffs=expected_diffs)


def scan_and_fix_operation(
    cfg,
    options,
    progress: Callable[[dict], None] | None = None,
) -> dict[str, Any]:
    """Single-pass scan + SAFE_AUTO fix + incremental modified-file post-scan sharing one TargetSourceIndex."""
    from odoo_migrator.analysis import DuplicateModuleError
    from odoo_migrator.reporting.json_report import register_protected_tree
    from odoo_migrator.rules.packs import SUPPORTED_MIGRATION_PAIRS, get_migration_pair_coverage
    from odoo_migrator.scanners.models import normalized as _normalize_obs

    register_protected_tree(cfg.target.community_path)
    register_protected_tree(cfg.target.enterprise_path)
    pair = (cfg.migration.from_version, cfg.migration.to_version)
    if pair not in SUPPORTED_MIGRATION_PAIRS:
        supported = ", ".join(f"{s}->{t}" for s, t in sorted(SUPPORTED_MIGRATION_PAIRS))
        raise ValueError(f"Unsupported migration version pair {pair[0]}->{pair[1]}. Supported transitions: {supported}.")

    discovery = discover_addons(cfg.project.addons_paths)
    if discovery.conflicts:
        conflicting_names = sorted(discovery.conflicts.keys())
        details = [f"{m}: {[str(c.path) for c in discovery.conflicts[m]]}" for m in conflicting_names]
        raise DuplicateModuleError(
            f"Duplicate module name(s) discovered across configured addons paths: {', '.join(conflicting_names)}. "
            f"Locations: {'; '.join(details)}. Aborting analysis to prevent ambiguous identity."
        )
    for diag in discovery.diagnostics:
        if diag.level == "error" and diag.code == "DUPLICATE_MODULE_NAME":
            raise DuplicateModuleError(diag.message)

    all_diagnostics = [diag.to_dict() for diag in discovery.diagnostics]
    index = (
        options.get("target_index")
        if options.get("target_index") is not None
        else resolve_configured_target_index(
            cfg,
            options.get("cache_path") or default_index_cache_path(cfg, options),
            diagnostics=all_diagnostics,
        )
    )
    target_fp, target_coverage = get_target_index_fingerprint(index.data if index else None)
    rules = get_starter_rule_registry()
    evaluators = build_starter_evaluator_registry()
    active_rules = rules.active(cfg.migration.from_version, cfg.migration.to_version)
    rule_set_fp = compute_rule_set_fingerprint(active_rules)
    config_fp = compute_config_fingerprint(cfg)
    pair_coverage = get_migration_pair_coverage(cfg.migration.from_version, cfg.migration.to_version)
    if pair_coverage == "partial":
        all_diagnostics.append({
            "level": "warning",
            "code": "PARTIAL_MIGRATION_PAIR_COVERAGE",
            "message": (
                f"Migration transition {pair[0]}->{pair[1]} uses core static rule coverage "
                f"({len(active_rules)} active rules); legacy 14->16 frontend/Bootstrap rules may require additional manual review."
            ),
        })
    if target_coverage == "community_only":
        all_diagnostics.append({
            "level": "warning",
            "code": "PARTIAL_TARGET_INDEX_COVERAGE",
            "message": (
                "Target source index covers Community only (Enterprise path not provided). "
                "Global module/model absence rules require both Community and Enterprise roots."
            ),
        })

    orchestrator = ScannerOrchestrator()
    obs_by_mod: dict[str, list[Any]] = {}
    all_observations: list[Any] = []
    skipped_scopes: set[str] = set()
    sorted_mods = sorted(discovery.modules.values(), key=lambda m: m.name)
    for mod in sorted_mods:
        mod_obs, parse_diags = orchestrator.scan_discovered_module(
            mod, absolute_paths=False, scan_config=cfg.scan, skipped_scopes=skipped_scopes,
        )
        obs_by_mod[mod.name] = mod_obs
        all_observations.extend(mod_obs)
        all_diagnostics.extend([d.to_dict() if hasattr(d, "to_dict") else dict(d) for d in parse_diags])

    mod_roots = {m.name: m.path.resolve() for m in sorted_mods}
    pre_ctx = build_project_context(discovery, all_observations)
    unloaded_by_mod: dict[str, set[str]] = {mod.name: _compute_unloaded_files(mod) for mod in sorted_mods}
    pre_ctx["unloaded_files"] = unloaded_by_mod

    rule_engine = RuleEngine(registry=rules, evaluators=evaluators)
    pre_findings = rule_engine.evaluate(
        observations=all_observations,
        target_index=index,
        source_version=cfg.migration.from_version,
        target_version=cfg.migration.to_version,
        project_context=pre_ctx,
    )
    _annotate_unloaded_findings(pre_findings, discovery, unloaded_by_mod=unloaded_by_mod)

    tool_ver = get_tool_version()
    pre_report = MigrationReport(
        schema_version=1,
        tool_version=tool_ver,
        from_version=cfg.migration.from_version,
        to_version=cfg.migration.to_version,
        findings=pre_findings,
        diagnostics=list(all_diagnostics),
        config_fingerprint=config_fp,
        target_index_fingerprint=target_fp,
        target_index_coverage=target_coverage,
        rule_set_fingerprint=rule_set_fp,
        ignored_scopes=sorted(skipped_scopes),
    )
    pre_report.sort_findings()
    pre_report.compute_summary()
    if options.get("pre_output_file"):
        write_json_report(pre_report, Path(options["pre_output_file"]))

    # Prepare absolute-path findings for FixEngine from the same scan (zero second disk read)
    abs_findings: list[Any] = []
    files_filter = {str(Path(p).resolve()) for p in options.get("files", [])}
    selected_rules = set(options.get("rules", []))
    for f in pre_findings:
        mod_name = (f.metadata or {}).get("module")
        raw_fp = str(f.file_path or "")
        if mod_name and mod_name in mod_roots and not Path(raw_fp).is_absolute():
            abs_fp = str((mod_roots[mod_name] / raw_fp).resolve())
            abs_f = _dc_replace(f, file_path=abs_fp)
        else:
            abs_f = f
        if (not files_filter or str(Path(abs_f.file_path).resolve()) in files_filter) and (
            not selected_rules or abs_f.rule_id in selected_rules
        ):
            abs_findings.append(abs_f)

    fix_engine = FixEngine(rule_registry=rules, target_index=index, project_context=pre_ctx)
    fix_engine.source_version, fix_engine.target_version = cfg.migration.from_version, cfg.migration.to_version
    fix_payload = _apply_prepared_fixes(cfg, options, fix_engine, abs_findings, progress=progress)

    written_set = {Path(p).resolve() for p in fix_payload.get("written_paths", [])}
    if not written_set:
        post_report = pre_report
    else:
        changed_by_mod: dict[str, set[Path]] = {}
        for mod in sorted_mods:
            m_root = mod_roots[mod.name]
            matched = {wp for wp in written_set if wp == mod.manifest_path.resolve() or wp.is_relative_to(m_root)}
            if matched:
                changed_by_mod[mod.name] = matched

        updated_observations: list[Any] = []
        post_unloaded = dict(unloaded_by_mod)
        for mod in sorted_mods:
            changed_paths = changed_by_mod.get(mod.name)
            if not changed_paths:
                updated_observations.extend(obs_by_mod[mod.name])
                continue
            changed_rels = {
                mod.manifest_path.name if wp == mod.manifest_path.resolve() else wp.relative_to(mod_roots[mod.name]).as_posix()
                for wp in changed_paths
            }
            kept_obs = [o for o in obs_by_mod[mod.name] if getattr(o, "file", "") not in changed_rels]
            fresh_obs, _ = orchestrator.scan_discovered_module(
                mod, absolute_paths=False, scan_config=cfg.scan, only_files=changed_paths,
            )
            mod_combined = _normalize_obs(kept_obs + fresh_obs)
            updated_observations.extend(mod_combined)
            post_unloaded[mod.name] = _compute_unloaded_files(mod)

        post_ctx = build_project_context(discovery, updated_observations)
        post_ctx["unloaded_files"] = post_unloaded
        post_findings = rule_engine.evaluate(
            observations=updated_observations,
            target_index=index,
            source_version=cfg.migration.from_version,
            target_version=cfg.migration.to_version,
            project_context=post_ctx,
        )
        _annotate_unloaded_findings(post_findings, discovery, unloaded_by_mod=post_unloaded)
        post_report = MigrationReport(
            schema_version=1,
            tool_version=tool_ver,
            from_version=cfg.migration.from_version,
            to_version=cfg.migration.to_version,
            findings=post_findings,
            diagnostics=list(all_diagnostics),
            config_fingerprint=config_fp,
            target_index_fingerprint=target_fp,
            target_index_coverage=target_coverage,
            rule_set_fingerprint=rule_set_fp,
            ignored_scopes=sorted(skipped_scopes),
        )
        post_report.sort_findings()
        post_report.compute_summary()

    if options.get("post_output_file"):
        write_json_report(post_report, Path(options["post_output_file"]))

    return {
        "exit_code": fix_payload.get("exit_code", 0),
        "pre_report": pre_report.to_dict(),
        "fix": fix_payload,
        "post_report": post_report.to_dict(),
    }


def _maybe_export_report_bundle(report_dict: dict[str, Any], options: dict[str, Any]) -> dict[str, str] | None:
    report_dir = options.get("report_dir")
    if not report_dir:
        return None
    from .reporting.technical_reports import export_report_bundle

    return export_report_bundle(
        report_dict,
        Path(report_dir),
        brand_name=str(options.get("brand_name") or ""),
        client_name=str(options.get("client_name") or ""),
        project_name=str(options.get("project_name") or ""),
        hourly_rate=float(options.get("hourly_rate") or 0.0),
        currency=str(options.get("currency") or "USD"),
    )


def execute(command: str, options: dict[str, Any], progress: Callable[[dict], None] | None = None) -> dict:
    """Return operation data and the existing CLI exit-code contract."""
    if command == "doctor":
        report = run_doctor(options.get("config"), cli_overrides=options)
        return {"exit_code": 0 if report.is_healthy else 3, **report.to_dict()}
    if command == "report":
        path = options.get("input_file") or load_config(options.get("config")).output.json_report
        report = MigrationReport.from_dict(read_json_report(Path(path)))
        report_dict = report.to_dict()
        result_payload: dict[str, Any] = {"exit_code": 0, "report": report_dict}
        exec_html = options.get("executive_html")
        if exec_html:
            from .reporting.executive_audit import (
                estimate_migration_effort,
                render_executive_html,
            )
            from .reporting.json_report import assert_safe_write_target

            audit = estimate_migration_effort(
                report_dict,
                brand_name=str(options.get("brand_name") or ""),
                client_name=str(options.get("client_name") or ""),
                project_name=str(options.get("project_name") or ""),
                hourly_rate=float(options.get("hourly_rate") or 0.0),
                currency=str(options.get("currency") or "USD"),
            )
            result_payload["executive_audit"] = audit
            html_out = Path(exec_html).resolve()
            assert_safe_write_target(html_out)
            atomic_write_text(html_out, render_executive_html(audit))
            result_payload["executive_html"] = str(html_out)
        tech_md = options.get("markdown")
        tech_csv = options.get("csv")
        tech_html = options.get("technical_html")
        if tech_md or tech_csv or tech_html:
            from .reporting.json_report import assert_safe_write_target
            from .reporting.technical_reports import (
                render_technical_csv,
                render_technical_html,
                render_technical_markdown,
            )

            include_waived = bool(options.get("show_waived", False))
            if tech_md:
                md_out = Path(tech_md).resolve()
                assert_safe_write_target(md_out)
                atomic_write_text(md_out, render_technical_markdown(report_dict, include_waived=include_waived))
                result_payload["technical_markdown"] = str(md_out)
            if tech_csv:
                csv_out = Path(tech_csv).resolve()
                assert_safe_write_target(csv_out)
                atomic_write_text(csv_out, render_technical_csv(report_dict, include_waived=include_waived))
                result_payload["technical_csv"] = str(csv_out)
            if tech_html:
                thtml_out = Path(tech_html).resolve()
                assert_safe_write_target(thtml_out)
                atomic_write_text(thtml_out, render_technical_html(report_dict, include_waived=include_waived))
                result_payload["technical_html"] = str(thtml_out)
        bundle = _maybe_export_report_bundle(report_dict, options)
        if bundle:
            result_payload["report_bundle"] = bundle
        return result_payload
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
        report_dict = report.to_dict()
        payload: dict[str, Any] = {
            "exit_code": compute_scan_exit_code(report, options.get("fail_on", "confirmed")),
            "report": report_dict,
        }
        bundle = _maybe_export_report_bundle(report_dict, options)
        if bundle:
            payload["report_bundle"] = bundle
        return payload
    if command == "fix":
        fix_payload = fix_operation(cfg, options, progress)
        if options.get("report_dir"):
            post_report, _ = scan(cfg, options)
            bundle = _maybe_export_report_bundle(post_report.to_dict(), options)
            if bundle:
                fix_payload["report_bundle"] = bundle
        return fix_payload
    if command == "scan_and_fix":
        return scan_and_fix_operation(cfg, options, progress)
    if command == "index":
        edition = (cfg.target.edition or "auto").strip().lower()
        if not cfg.target.community_path and edition == "community":
            from .target_index.bundled import bundled_community_index_path, load_bundled_community_index

            bundled = load_bundled_community_index(cfg.migration.to_version)
            if bundled is None:
                raise ValueError(
                    f"No bundled Community index available for Odoo {cfg.migration.to_version}; configure target.community_path."
                )
            fingerprint, coverage = get_target_index_fingerprint(bundled.data)
            return {"exit_code": 0, "summary": {
                "Community modules indexed": sum(m.origin.value == "community" for m in bundled.modules.values()),
                "Enterprise modules indexed": 0,
                "Models": len(bundled.models), "Fields": sum(len(v) for v in bundled.data.fields.values()),
                "Methods": sum(len(v) for v in bundled.data.methods.values()), "Views": len(bundled.views),
                "XML IDs": len(bundled.xmlids), "Assets": len(bundled.data.assets),
                "Cache": f"bundled ({bundled_community_index_path(cfg.migration.to_version).name})"},
                "fingerprint": fingerprint, "coverage": coverage, "diagnostics": []}
        community = Path(cfg.target.community_path).resolve()
        if not cfg.target.community_path or not community.is_dir():
            raise ValueError("Target community path not configured or does not exist.")
        if edition == "enterprise" and (not cfg.target.enterprise_path or not Path(cfg.target.enterprise_path).resolve().is_dir()):
            raise ValueError("Target enterprise path is required and must exist when target.edition is 'enterprise'.")
        if edition == "auto" and cfg.target.enterprise_path and not Path(cfg.target.enterprise_path).resolve().is_dir():
            raise ValueError(f"Configured target enterprise path does not exist: {cfg.target.enterprise_path}")
        enterprise = None if edition == "community" else (Path(cfg.target.enterprise_path).resolve() if cfg.target.enterprise_path else None)
        if enterprise and not enterprise.is_dir():
            enterprise = None
        cache = Path(options.get("cache_path") or default_index_cache_path(cfg, options))
        if cache.exists() and cache.is_dir():
            cache = cache / f"target-v{cfg.migration.to_version}-index.json"
        if is_protected_reference_tree(cache.resolve()):
            raise ValueError("Cache path is inside a protected reference tree")
        index = build_target_index(community_root=community, enterprise_root=enterprise,
                                   cache_path=cache, force_rebuild=options.get("force", False),
                                   is_complete_target=(enterprise is not None) or (edition == "community"),
                                   target_version=cfg.migration.to_version,
                                   edition=edition)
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
            cache_path = options.get("cache_path") or default_index_cache_path(cfg, options)
            target_index = resolve_configured_target_index(cfg, cache_path)
            report, discovery = run_migration_scan(cfg, target_index=target_index, cache_path=cache_path)
            scanner = ScannerOrchestrator()
            obs = []
            for mod in sorted(discovery.modules.values(), key=lambda m: m.name):
                mod_obs, _ = scanner.scan_discovered_module(mod, absolute_paths=False, scan_config=cfg.scan)
                obs.extend(mod_obs)
            proj_ctx = build_project_context(discovery, obs)
            issues = check_idempotence(
                report.findings,
                cfg.project.addons_paths,
                module_roots={m.name: m.path for m in discovery.modules.values()},
                target_index=target_index,
                project_context=proj_ctx,
                source_version=cfg.migration.from_version,
                target_version=cfg.migration.to_version,
            )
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
