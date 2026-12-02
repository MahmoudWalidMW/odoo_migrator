"""Canonical shared migration analysis service reusing Phases 1-5 components."""

import ast
from pathlib import Path
from typing import Any

from odoo_migrator.config import Config, compute_config_fingerprint
from odoo_migrator.discovery.addons import DiscoveryResult, DiscoveredModule, discover_addons
from odoo_migrator.domain.enums import Impact
from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.rules.engine import RuleEngine
from odoo_migrator.rules.evaluation import EvaluatorRegistry
from odoo_migrator.rules.registry import RuleRegistry, compute_rule_set_fingerprint
from odoo_migrator.rules.starter_rules import (
    build_starter_evaluator_registry,
    get_starter_rule_registry,
)
from odoo_migrator.scanners.orchestrator import ScannerOrchestrator
from odoo_migrator.target_index.cache import (
    get_target_index_fingerprint,
    is_cache_valid,
    load_index_cache,
)
from odoo_migrator.target_index.builder import TargetSourceIndex, build_target_index


class DuplicateModuleError(Exception):
    """Raised when duplicate module names exist across configured addons paths."""
    pass


def get_tool_version() -> str:
    """Resolve the canonical tool version dynamically."""
    try:
        from importlib.metadata import version
        return version("odoo-migrator")
    except Exception:
        import odoo_migrator
        return getattr(odoo_migrator, "__version__", "0.1.0-dev")


def build_project_context(
    discovery: DiscoveryResult | None,
    observations: list[Any],
) -> dict[str, Any]:
    """Build cross-custom-addon symbol context from discovered modules and observations."""
    discovered_modules: set[str] = set()
    module_roots: dict[str, Path] = {}
    if discovery is not None:
        discovered_modules.update(discovery.modules.keys())
        for mname, mobj in discovery.modules.items():
            module_roots[mname] = mobj.path

    project_models: set[str] = set()
    project_xmlids: set[str] = set()
    project_views: dict[str, dict[str, Any]] = {}
    project_fields: dict[str, set[str]] = {}
    project_field_comodels: dict[tuple[str, str], str] = {}
    project_dependencies: dict[str, set[str]] = {}
    computed_field_store_modes: dict[tuple[str, str], set[bool]] = {}
    project_scss_variables: set[str] = set()
    project_scss_mixins: set[str] = set()

    for obs in observations:
        if getattr(obs, "module", None):
            discovered_modules.add(obs.module)
        kind = getattr(obs, "kind", "")
        data = getattr(obs, "data", {}) or {}
        ctx = getattr(obs, "context", {}) or {}

        if kind == "MODEL_DECLARATION" and data.get("attribute") == "_name":
            val = data.get("value")
            if isinstance(val, str) and val:
                project_models.add(val)
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, str) and item:
                        project_models.add(item)
        elif kind == "FIELD":
            model_name = ctx.get("model_name")
            field_name = data.get("name")
            if isinstance(model_name, str) and isinstance(field_name, str):
                project_fields.setdefault(model_name, set()).add(field_name)
                comodel = data.get("comodel")
                if isinstance(comodel, str) and comodel:
                    project_field_comodels[(model_name, field_name)] = comodel
            keywords = data.get("keywords") or {}
            compute_name = keywords.get("compute")
            if isinstance(model_name, str) and isinstance(compute_name, str):
                store_value = keywords.get("store", False)
                computed_field_store_modes.setdefault((model_name, compute_name), set()).add(bool(store_value))
        elif kind == "MANIFEST_DEPENDS":
            values = data.get("value") or []
            if isinstance(values, (list, tuple, set)):
                project_dependencies.setdefault(obs.module, set()).update(item for item in values if isinstance(item, str))
        elif kind == "SCSS_VAR_DECL":
            vname = data.get("name")
            if isinstance(vname, str) and vname:
                project_scss_variables.add(vname)
        elif kind == "SCSS_MIXIN_DECL":
            mname = data.get("name")
            if isinstance(mname, str) and mname:
                project_scss_mixins.add(mname)
        elif kind in ("XML_RECORD", "QWEB_TEMPLATE"):
            rec_id = data.get("id")
            if isinstance(rec_id, str) and rec_id:
                project_xmlids.add(rec_id)
                if "." not in rec_id and getattr(obs, "module", ""):
                    qualified = f"{obs.module}.{rec_id}"
                    project_xmlids.add(qualified)
                else:
                    qualified = rec_id
                if data.get("model") == "ir.ui.view" or kind == "QWEB_TEMPLATE":
                    raw_arch = data.get("arch") or ""
                    view_meta = {
                        "xmlid": qualified,
                        "module": getattr(obs, "module", ""),
                        "model": ctx.get("view_model", ""),
                        "file": getattr(obs, "file", ""),
                        "arch": raw_arch,
                        "inherit_id": data.get("inherit_id") or ctx.get("parent_xmlid"),
                    }
                    project_views[rec_id] = view_meta
                    project_views[qualified] = view_meta

    return {
        "discovered_modules": frozenset(discovered_modules),
        "project_models": frozenset(project_models),
        "project_xmlids": frozenset(project_xmlids),
        "project_views": project_views,
        "project_fields": {model: frozenset(fields) for model, fields in project_fields.items()},
        "project_field_comodels": dict(project_field_comodels),
        "project_dependencies": {module: frozenset(deps) for module, deps in project_dependencies.items()},
        "computed_field_store_modes": {
            key: frozenset(values) for key, values in computed_field_store_modes.items()
        },
        "project_scss_variables": frozenset(project_scss_variables),
        "project_scss_mixins": frozenset(project_scss_mixins),
        "module_roots": module_roots,
    }


_INDEX_MEM_CACHE: dict[tuple[str, float, str, str, int, str], TargetSourceIndex] = {}


def resolve_configured_target_index(
    config: Config,
    cache_path: str | Path | None = None,
    diagnostics: list[dict[str, Any]] | None = None,
) -> TargetSourceIndex | None:
    """Resolve TargetSourceIndex from configured paths, local cache, or bundled Community index."""
    edition = (config.target.edition or "auto").strip().lower()
    if not config.target.community_path:
        if edition == "community":
            from odoo_migrator.target_index.bundled import load_bundled_community_index

            bundled = load_bundled_community_index(config.migration.to_version)
            if bundled is not None:
                return bundled
            if diagnostics is not None:
                diagnostics.append({
                    "level": "warning",
                    "code": "BUNDLED_COMMUNITY_INDEX_MISSING",
                    "message": f"No bundled Community index found for Odoo {config.migration.to_version}; configure target.community_path.",
                })
        return None
    cache_path_obj = Path(cache_path or f".odoo-migrator/cache/target-v{config.migration.to_version}-index.json").resolve()
    cache_key_path = str(cache_path_obj)
    c_str = str(Path(config.target.community_path).resolve())
    e_str = "" if edition == "community" else (str(Path(config.target.enterprise_path).resolve()) if config.target.enterprise_path else "")

    c_path = Path(config.target.community_path)
    e_path = None if edition == "community" else (Path(config.target.enterprise_path) if config.target.enterprise_path else None)
    if c_path.exists() and c_path.is_dir():
        valid_e_path = e_path if (e_path and e_path.exists() and e_path.is_dir()) else None
        pre_mtime = cache_path_obj.stat().st_mtime if cache_path_obj.exists() else 0.0
        mem_key = (cache_key_path, pre_mtime, c_str, e_str, int(config.migration.to_version), edition)
        if mem_key in _INDEX_MEM_CACHE:
            return _INDEX_MEM_CACHE[mem_key]
        try:
            idx = build_target_index(
                community_root=c_path,
                enterprise_root=valid_e_path,
                cache_path=cache_path_obj,
                force_rebuild=False,
                is_complete_target=(valid_e_path is not None) or (edition == "community"),
                target_version=config.migration.to_version,
                edition=edition,
            )
            post_mtime = cache_path_obj.stat().st_mtime if cache_path_obj.exists() else 0.0
            for stale_key in [k for k in _INDEX_MEM_CACHE if k[0] == cache_key_path and k[1] != post_mtime]:
                _INDEX_MEM_CACHE.pop(stale_key, None)
            post_key = (cache_key_path, post_mtime, c_str, e_str, int(config.migration.to_version), edition)
            _INDEX_MEM_CACHE[post_key] = idx
            return idx
        except Exception as exc:
            if diagnostics is not None:
                diagnostics.append({
                    "level": "warning",
                    "code": "TARGET_INDEX_LOAD_ERROR",
                    "message": f"Failed to load or build target source index from '{c_path}': {exc}",
                })
    return None


def run_migration_scan(
    config: Config,
    target_index: TargetSourceIndex | None = None,
    rule_registry: RuleRegistry | None = None,
    evaluator_registry: EvaluatorRegistry | None = None,
    cache_path: str | Path | None = None,
) -> tuple[MigrationReport, DiscoveryResult]:
    """
    Run canonical migration analysis across configured addons paths.
    
    Guarantees:
    - Rejects duplicate module names with DuplicateModuleError before scanning or generating findings.
    - Sourced from active production rules for configured version bounds.
    - Zero writes to scanned addon files or Odoo reference trees.
    - Deterministic findings and canonical fingerprints.
    """
    # 1. Discovery
    from odoo_migrator.rules.packs import SUPPORTED_MIGRATION_PAIRS, get_migration_pair_coverage

    pair = (config.migration.from_version, config.migration.to_version)
    if pair not in SUPPORTED_MIGRATION_PAIRS:
        supported = ", ".join(f"{s}->{t}" for s, t in sorted(SUPPORTED_MIGRATION_PAIRS))
        raise ValueError(
            f"Unsupported migration version pair {pair[0]}->{pair[1]}. Supported transitions: {supported}."
        )
    pair_coverage = get_migration_pair_coverage(config.migration.from_version, config.migration.to_version)
    discovery = discover_addons(config.project.addons_paths)

    # 2. Strict duplicate module rejection
    if discovery.conflicts:
        conflicting_names = sorted(discovery.conflicts.keys())
        details = [
            f"{m}: {[str(c.path) for c in discovery.conflicts[m]]}"
            for m in conflicting_names
        ]
        raise DuplicateModuleError(
            f"Duplicate module name(s) discovered across configured addons paths: {', '.join(conflicting_names)}. "
            f"Locations: {'; '.join(details)}. Aborting analysis to prevent ambiguous identity."
        )

    for diag in discovery.diagnostics:
        if diag.level == "error" and diag.code == "DUPLICATE_MODULE_NAME":
            raise DuplicateModuleError(diag.message)

    all_diagnostics = [diag.to_dict() for diag in discovery.diagnostics]

    # 3. Target Source Index resolution
    resolved_target_index = (
        target_index
        if target_index is not None
        else resolve_configured_target_index(config, cache_path, diagnostics=all_diagnostics)
    )

    target_fp, target_coverage = get_target_index_fingerprint(
        resolved_target_index.data if resolved_target_index else None
    )

    # 4. Rules & Evaluators
    rules = rule_registry or get_starter_rule_registry()
    evaluators = evaluator_registry or build_starter_evaluator_registry()
    active_rules = rules.active(
        source_version=config.migration.from_version,
        target_version=config.migration.to_version,
    )
    rule_set_fp = compute_rule_set_fingerprint(active_rules)
    config_fp = compute_config_fingerprint(config)

    # 5. Scanner orchestration
    orchestrator = ScannerOrchestrator()
    all_observations = []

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

    skipped_scopes: set[str] = set()
    for mod in sorted(discovery.modules.values(), key=lambda m: m.name):
        observations, parse_diagnostics = orchestrator.scan_discovered_module(
            mod, absolute_paths=False, scan_config=config.scan, skipped_scopes=skipped_scopes,
        )
        all_observations.extend(observations)
        all_diagnostics.extend([d.to_dict() if hasattr(d, "to_dict") else dict(d) for d in parse_diagnostics])

    project_context = build_project_context(discovery, all_observations)
    unloaded_by_mod: dict[str, set[str]] = {
        mod.name: _compute_unloaded_files(mod) for mod in discovery.modules.values()
    }
    project_context["unloaded_files"] = unloaded_by_mod

    # 6. Rule evaluation
    engine = RuleEngine(
        registry=rules,
        evaluators=evaluators,
    )
    findings = engine.evaluate(
        observations=all_observations,
        target_index=resolved_target_index,
        source_version=config.migration.from_version,
        target_version=config.migration.to_version,
        project_context=project_context,
    )
    _annotate_unloaded_findings(findings, discovery, unloaded_by_mod=unloaded_by_mod)

    # 7. Construct MigrationReport
    report = MigrationReport(
        schema_version=1,
        tool_version=get_tool_version(),
        from_version=config.migration.from_version,
        to_version=config.migration.to_version,
        findings=findings,
        diagnostics=all_diagnostics,
        config_fingerprint=config_fp,
        target_index_fingerprint=target_fp,
        target_index_coverage=target_coverage,
        rule_set_fingerprint=rule_set_fp,
        ignored_scopes=sorted(skipped_scopes),
    )
    report.sort_findings()
    report.compute_summary()

    return report, discovery


_EXEMPT_UNLOADED_TOP_DIRS = frozenset({"tests", "migrations", "static", "i18n", "populate"})


def _resolve_import_targets(mod_root: Path, current_file: Path, mod_name: str, node: ast.AST) -> list[Path]:
    """Resolve intra-addon Python file targets from an Import or ImportFrom AST node."""
    targets: list[Path] = []
    if isinstance(node, ast.ImportFrom):
        if node.level >= 1:
            base_dir = current_file.parent
            for _ in range(node.level - 1):
                base_dir = base_dir.parent
            if node.module:
                sub_parts = node.module.split(".")
                mod_base = base_dir.joinpath(*sub_parts)
                targets.append(mod_base.with_suffix(".py"))
                targets.append(mod_base / "__init__.py")
                sub_dir = mod_base
            else:
                sub_dir = base_dir
            for alias in node.names:
                if alias.name == "*":
                    continue
                targets.append(sub_dir / f"{alias.name}.py")
                targets.append(sub_dir / alias.name / "__init__.py")
        elif node.module:
            parts = node.module.split(".")
            if parts[:2] == ["odoo", "addons"] and len(parts) >= 3 and parts[2] == mod_name:
                rel_parts = parts[3:]
            elif parts[0] == mod_name:
                rel_parts = parts[1:]
            else:
                rel_parts = []
            if rel_parts:
                mod_base = mod_root.joinpath(*rel_parts)
                targets.append(mod_base.with_suffix(".py"))
                targets.append(mod_base / "__init__.py")
                for alias in node.names:
                    if alias.name != "*":
                        targets.append(mod_base / f"{alias.name}.py")
                        targets.append(mod_base / alias.name / "__init__.py")
    elif isinstance(node, ast.Import):
        for alias in node.names:
            parts = alias.name.split(".")
            if parts[:2] == ["odoo", "addons"] and len(parts) >= 3 and parts[2] == mod_name:
                rel_parts = parts[3:]
            elif parts[0] == mod_name:
                rel_parts = parts[1:]
            else:
                continue
            if rel_parts:
                mod_base = mod_root.joinpath(*rel_parts)
                targets.append(mod_base.with_suffix(".py"))
                targets.append(mod_base / "__init__.py")
    return targets


def _compute_unloaded_files(mod: DiscoveredModule) -> set[str]:
    """Return relative file paths in an addon that are not loaded by __init__.py or __manifest__.py."""
    unloaded: set[str] = set()
    mod_root = mod.path.resolve()
    root_init = mod_root / "__init__.py"

    # 1. Transitive Python import reachability from root __init__.py (when non-empty)
    if root_init.is_file() and root_init.read_text(encoding="utf-8", errors="ignore").strip():
        reachable_py: set[Path] = set()
        queue: list[Path] = [root_init]
        while queue:
            cur = queue.pop(0).resolve()
            if cur in reachable_py or not cur.is_file():
                continue
            try:
                cur.relative_to(mod_root)
            except ValueError:
                continue
            reachable_py.add(cur)
            try:
                tree = ast.parse(cur.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                continue
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    for cand in _resolve_import_targets(mod_root, cur, mod.name, node):
                        resolved = cand.resolve()
                        if resolved.is_file() and resolved not in reachable_py:
                            queue.append(resolved)

        for py_path in mod_root.rglob("*.py"):
            resolved = py_path.resolve()
            rel = resolved.relative_to(mod_root).as_posix()
            parts = Path(rel).parts
            if not parts or any(p.startswith(".") or p == "__pycache__" for p in parts):
                continue
            if parts[0] in _EXEMPT_UNLOADED_TOP_DIRS:
                continue
            if parts[-1] in {"__init__.py", "__manifest__.py", "__openerp__.py"}:
                continue
            if resolved not in reachable_py:
                unloaded.add(rel)

    # 2. Manifest data/demo/qweb reachability for XML/CSV files
    manifest: dict[str, Any] = {}
    if mod.manifest_path.is_file():
        try:
            parsed_manifest = ast.literal_eval(mod.manifest_path.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(parsed_manifest, dict):
                manifest = parsed_manifest
        except Exception:
            manifest = {}
    if manifest:
        declared_data: set[str] = set()
        for key in ("data", "demo", "qweb"):
            vals = manifest.get(key)
            if isinstance(vals, (list, tuple)):
                for item in vals:
                    if isinstance(item, str):
                        declared_data.add(item.lstrip("./"))
        if declared_data:
            for ext in ("*.xml", "*.csv"):
                for data_path in mod_root.rglob(ext):
                    rel = data_path.resolve().relative_to(mod_root).as_posix()
                    parts = Path(rel).parts
                    if not parts or any(p.startswith(".") for p in parts):
                        continue
                    if parts[0] in _EXEMPT_UNLOADED_TOP_DIRS:
                        continue
                    if rel not in declared_data:
                        unloaded.add(rel)

    return unloaded


def _annotate_unloaded_findings(
    findings: list[Any],
    discovery: DiscoveryResult,
    unloaded_by_mod: dict[str, set[str]] | None = None,
) -> None:
    """Tag findings in unimported/unloaded files and downgrade BLOCKER to COMPATIBILITY."""
    if unloaded_by_mod is None:
        unloaded_by_mod = {
            mod.name: _compute_unloaded_files(mod) for mod in discovery.modules.values()
        }
    mod_roots = {mod.name: mod.path.resolve() for mod in discovery.modules.values()}
    for finding in findings:
        mod_name = (finding.metadata or {}).get("module") or (finding.target_context or {}).get("source_provider")
        if not mod_name:
            continue
        raw_path = str(finding.file_path or "")
        rel_path = raw_path.lstrip("./")
        mod_root = mod_roots.get(mod_name)
        if mod_root is not None and Path(raw_path).is_absolute():
            try:
                rel_path = Path(raw_path).resolve().relative_to(mod_root).as_posix()
            except ValueError:
                pass
        if rel_path in unloaded_by_mod.get(mod_name, ()):
            finding.metadata["unloaded"] = True
            if finding.impact is Impact.BLOCKER:
                finding.impact = Impact.COMPATIBILITY
