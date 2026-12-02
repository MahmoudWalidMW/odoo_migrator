"""Environment, dependency, target index, and configuration health check (doctor)."""

from dataclasses import dataclass, field
from pathlib import Path
import sys
import tempfile
from typing import Any

from odoo_migrator.config import Config, ConfigError, load_config, merge_cli_overrides
from odoo_migrator.rules.packs import KNOWN_PACKS, compose_packs
from odoo_migrator.rules.starter_rules import get_starter_rule_registry
from odoo_migrator.target_index.cache import load_index_cache


@dataclass
class DoctorCheck:
    """Individual health check item."""
    name: str
    passed: bool
    message: str
    details: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "message": self.message,
            "details": self.details,
        }


@dataclass
class DoctorReport:
    """Aggregated doctor inspection report."""
    checks: list[DoctorCheck] = field(default_factory=list)

    @property
    def is_healthy(self) -> bool:
        return all(c.passed for c in self.checks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "healthy": self.is_healthy,
            "checks": [c.to_dict() for c in self.checks],
        }


def check_python_version() -> DoctorCheck:
    v = sys.version_info
    passed = (v.major, v.minor) >= (3, 11)
    msg = f"Python {v.major}.{v.minor}.{v.micro} (>= 3.11 required)"
    return DoctorCheck(
        name="python_version",
        passed=passed,
        message=msg,
        details=sys.executable,
    )


def check_dependencies() -> list[DoctorCheck]:
    checks = []
    # lxml
    try:
        import lxml.etree  # noqa: F401
        import lxml
        checks.append(DoctorCheck("lxml", True, f"lxml {getattr(lxml, '__version__', 'available')}"))
    except ImportError as e:
        checks.append(DoctorCheck("lxml", False, f"lxml is missing: {e}"))

    # libcst
    try:
        import libcst  # noqa: F401
        checks.append(DoctorCheck("libcst", True, f"libcst {getattr(libcst, '__version__', 'available')}"))
    except ImportError as e:
        checks.append(DoctorCheck("libcst", False, f"libcst is missing: {e}"))

    return checks


def check_configuration(
    config_path: str | Path | None = None,
    cli_overrides: Any = None,
) -> tuple[DoctorCheck, Config | None]:
    try:
        cfg = load_config(config_path)
        if cli_overrides is not None:
            cfg = merge_cli_overrides(cfg, cli_overrides)
        return DoctorCheck("configuration", True, "Configuration loaded and validated"), cfg
    except ConfigError as e:
        return DoctorCheck("configuration", False, f"Configuration error: {e}"), None


def check_addons_paths(cfg: Config) -> DoctorCheck:
    missing = []
    for p in cfg.project.addons_paths:
        path = Path(p)
        if not path.exists() or not path.is_dir():
            missing.append(str(p))
    if missing:
        return DoctorCheck(
            name="addons_paths",
            passed=False,
            message=f"Missing or invalid addons directory: {', '.join(missing)}",
        )
    return DoctorCheck(
        name="addons_paths",
        passed=True,
        message=f"Addons paths verified ({len(cfg.project.addons_paths)} configured)",
    )


def check_target_source(cfg: Config) -> DoctorCheck:
    edition = (cfg.target.edition or "auto").strip().lower()
    if edition == "enterprise":
        if not cfg.target.community_path or not Path(cfg.target.community_path).is_dir():
            return DoctorCheck(
                name="target_source",
                passed=False,
                message="Target community path is required and must exist when edition='enterprise'.",
            )
        if not cfg.target.enterprise_path or not Path(cfg.target.enterprise_path).is_dir():
            return DoctorCheck(
                name="target_source",
                passed=False,
                message="Target enterprise path is required and must exist when edition='enterprise'.",
            )
        return DoctorCheck(
            name="target_source",
            passed=True,
            message=f"Target Community & Enterprise sources verified ({cfg.target.community_path})",
        )

    if cfg.target.enterprise_path and not Path(cfg.target.enterprise_path).is_dir():
        return DoctorCheck(
            name="target_source",
            passed=False,
            message=f"Configured target enterprise path does not exist: {cfg.target.enterprise_path}",
        )

    if not cfg.target.community_path:
        return DoctorCheck(
            name="target_source",
            passed=True,
            message="No target community path configured",
        )
    p = Path(cfg.target.community_path)
    if not p.exists() or not p.is_dir():
        return DoctorCheck(
            name="target_source",
            passed=False,
            message=f"Configured target community path does not exist: {p}",
        )
    return DoctorCheck(
        name="target_source",
        passed=True,
        message=f"Target community source found at {p}",
    )


def check_report_directory_writable(cfg: Config) -> DoctorCheck:
    report_file = Path(cfg.output.json_report)
    target_dir = report_file.parent
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target_dir, prefix=".test_write_") as tmp:
            tmp.write(b"ok")
        return DoctorCheck(
            name="report_directory",
            passed=True,
            message=f"Report directory is writable: {target_dir}",
        )
    except Exception as e:
        return DoctorCheck(
            name="report_directory",
            passed=False,
            message=f"Cannot write to report directory {target_dir}: {e}",
        )


def _cache_path(cfg: Config, cli_overrides: Any = None) -> Path:
    override = cli_overrides.get("cache_path") if isinstance(cli_overrides, dict) else getattr(cli_overrides, "cache_path", None)
    config_path = cli_overrides.get("config") if isinstance(cli_overrides, dict) else getattr(cli_overrides, "config", None)
    cfg_parent = Path(config_path).resolve().parent if config_path else Path.cwd()
    migrator_dir = cfg_parent if cfg_parent.name == ".odoo-migrator" else cfg_parent / ".odoo-migrator"
    path = Path(override) if override else migrator_dir / "cache" / f"target-v{cfg.migration.to_version}-index.json"
    if path.exists() and path.is_dir():
        path = path / f"target-v{cfg.migration.to_version}-index.json"
    return path


def check_target_index_cache(cfg: Config, cli_overrides: Any = None) -> DoctorCheck:
    """
    Verify target source index cache without mutating it.
    Suggests only real CLI commands (e.g. 'odoo-migrator index' or 'odoo-migrator index --force').
    """
    cache_path = _cache_path(cfg, cli_overrides)
    explicit_cache = (
        cli_overrides.get("cache_path")
        if isinstance(cli_overrides, dict)
        else getattr(cli_overrides, "cache_path", None)
    )
    if not cache_path.exists():
        if not cfg.target.community_path and not explicit_cache:
            if (cfg.target.edition or "auto").strip().lower() == "community":
                from odoo_migrator.target_index.bundled import has_bundled_community_index

                if has_bundled_community_index(cfg.migration.to_version):
                    return DoctorCheck(
                        name="target_index_cache",
                        passed=True,
                        message=f"Using pre-built bundled Odoo {cfg.migration.to_version} Community index.",
                    )
            return DoctorCheck(
                name="target_index_cache",
                passed=True,
                message="Target source not configured; target index cache skipped.",
                details="Configure target.community_path, set target.edition='community', or pass --cache to enable target index checks.",
            )
        return DoctorCheck(
            name="target_index_cache",
            passed=False,
            message="Target source index cache does not exist.",
            details="Run 'odoo-migrator index' to build target source cache.",
        )

    try:
        data = load_index_cache(cache_path)
        if data is None:
            return DoctorCheck(
                name="target_index_cache",
                passed=False,
                message="Target source index cache is unreadable.",
                details="Run 'odoo-migrator index --force' to rebuild target source cache.",
            )
        return DoctorCheck(
            name="target_index_cache",
            passed=True,
            message=f"Target source index cache valid (v{data.metadata.target_version}, strategy: {data.metadata.fingerprint_strategy}).",
            details=str(cache_path),
        )
    except Exception as e:
        return DoctorCheck(
            name="target_index_cache",
            passed=False,
            message=f"Target source index cache invalid: {e}",
            details="Run 'odoo-migrator index --force' to rebuild target source cache.",
        )


def check_target_version_match(cfg: Config, cli_overrides: Any = None) -> DoctorCheck:
    """Check that configured target version matches index cache metadata if cache exists."""
    cache_path = _cache_path(cfg, cli_overrides)
    if not cache_path.exists():
        return DoctorCheck(
            name="target_version_match",
            passed=True,
            message="Target cache not present; skipping version match check.",
        )

    try:
        data = load_index_cache(cache_path)
        if data and data.metadata.target_version != cfg.migration.to_version:
            return DoctorCheck(
                name="target_version_match",
                passed=False,
                message=(
                    f"Configured migration to_version ({cfg.migration.to_version}) does not match "
                    f"target index version ({data.metadata.target_version})."
                ),
                details="Run 'odoo-migrator index --force' to rebuild index for the configured version.",
            )
        return DoctorCheck(
            name="target_version_match",
            passed=True,
            message=f"Target index version matches configured to_version ({cfg.migration.to_version}).",
        )
    except Exception as e:
        return DoctorCheck(
            name="target_version_match",
            passed=False,
            message=f"Unable to read target index version: {e}",
        )


def check_rule_packs_available(cfg: Config) -> DoctorCheck:
    """Verify that all required rule packs for the migration are available."""
    try:
        packs = compose_packs(cfg.migration.from_version, cfg.migration.to_version)
        missing = [p for p in packs if p not in KNOWN_PACKS]
        if missing:
            return DoctorCheck(
                name="rule_packs_available",
                passed=False,
                message=f"Missing required rule packs: {', '.join(missing)}",
            )
        registry = get_starter_rule_registry()
        active_rules = registry.active(cfg.migration.from_version, cfg.migration.to_version)
        return DoctorCheck(
            name="rule_packs_available",
            passed=True,
            message=f"Rule packs verified ({len(packs)} packs, {len(active_rules)} active production rules)",
        )
    except Exception as e:
        return DoctorCheck(
            name="rule_packs_available",
            passed=False,
            message=f"Error checking rule packs: {e}",
        )


def check_fixture_schemas() -> DoctorCheck:
    """Verify that test fixture metadata schemas are valid."""
    fixture_dir = Path("tests/fixtures")
    if not fixture_dir.exists():
        return DoctorCheck(
            name="fixture_schemas",
            passed=True,
            message="Fixture directory not present in runtime environment.",
        )

    errors = []
    manifest_count = 0
    for p in fixture_dir.rglob("__manifest__.py"):
        manifest_count += 1
        try:
            from odoo_migrator.discovery.manifests import parse_manifest
            parsed = parse_manifest(p)
            if not isinstance(parsed.raw_data, dict):
                errors.append(f"{p}: not a dict")
        except Exception as e:
            errors.append(f"{p}: {e}")

    if errors:
        return DoctorCheck(
            name="fixture_schemas",
            passed=False,
            message=f"Fixture schema errors found in {len(errors)} fixtures: {'; '.join(errors[:3])}",
        )
    return DoctorCheck(
        name="fixture_schemas",
        passed=True,
        message=f"All fixture metadata schemas valid ({manifest_count} manifests checked).",
    )


def check_offline_guarantee() -> DoctorCheck:
    forbidden = ("requests", "httpx", "urllib.request", "openai")
    imported_by_core: set[str] = set()
    for mod_name, mod in list(sys.modules.items()):
        if not mod_name.startswith("odoo_migrator") or mod is None:
            continue
        for val in getattr(mod, "__dict__", {}).values():
            target_name = getattr(val, "__name__", None) or getattr(val, "__module__", None) or ""
            for pkg in forbidden:
                if target_name == pkg or target_name.startswith(f"{pkg}."):
                    imported_by_core.add(pkg)
    if "pytest" not in sys.modules:
        for pkg in forbidden:
            if pkg in sys.modules:
                imported_by_core.add(pkg)
    if imported_by_core:
        return DoctorCheck(
            name="offline_guarantee",
            passed=False,
            message=f"Forbidden network modules loaded: {', '.join(sorted(imported_by_core))}",
        )
    return DoctorCheck(
        name="offline_guarantee",
        passed=True,
        message="No network dependencies loaded. Tool is offline-ready.",
    )


def run_doctor(config_path: str | Path | None = None, cli_overrides: Any = None) -> DoctorReport:
    """Run all environment, target index, rule packs, and health checks."""
    report = DoctorReport()
    report.checks.append(check_python_version())
    report.checks.extend(check_dependencies())

    config_check, cfg = check_configuration(config_path, cli_overrides=cli_overrides)
    report.checks.append(config_check)

    if cfg:
        report.checks.append(check_addons_paths(cfg))
        report.checks.append(check_target_source(cfg))
        report.checks.append(check_report_directory_writable(cfg))
        report.checks.append(check_target_index_cache(cfg, cli_overrides))
        report.checks.append(check_target_version_match(cfg, cli_overrides))
        report.checks.append(check_rule_packs_available(cfg))

    report.checks.append(check_fixture_schemas())
    report.checks.append(check_offline_guarantee())
    return report
