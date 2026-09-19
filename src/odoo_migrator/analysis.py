"""Canonical shared migration analysis service reusing Phases 1-5 components."""

from pathlib import Path
from typing import Any

from odoo_migrator.config import Config, compute_config_fingerprint
from odoo_migrator.discovery.addons import DiscoveryResult, discover_addons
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
from odoo_migrator.target_index.builder import TargetSourceIndex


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


def run_migration_scan(
    config: Config,
    target_index: TargetSourceIndex | None = None,
    rule_registry: RuleRegistry | None = None,
    evaluator_registry: EvaluatorRegistry | None = None,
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

    # 3. Target Source Index resolution
    resolved_target_index = target_index
    if resolved_target_index is None:
        cache_path = Path(".odoo-migrator/cache/target-v19-index.json")
        if cache_path.exists():
            try:
                cached_data = load_index_cache(cache_path)
                if cached_data:
                    resolved_target_index = TargetSourceIndex(cached_data)
            except Exception:
                resolved_target_index = None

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
    all_diagnostics = [diag.to_dict() for diag in discovery.diagnostics]

    for mod in sorted(discovery.modules.values(), key=lambda m: m.name):
        observations, parse_diagnostics = orchestrator.scan_discovered_module(mod, absolute_paths=False)
        all_observations.extend(observations)
        all_diagnostics.extend([d.to_dict() if hasattr(d, "to_dict") else dict(d) for d in parse_diagnostics])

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
    )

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
    )
    report.sort_findings()
    report.compute_summary()

    return report, discovery
