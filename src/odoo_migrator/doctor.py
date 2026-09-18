"""Environment, dependency, and configuration health check (doctor)."""

from dataclasses import dataclass, field
from pathlib import Path
import sys
import tempfile
from typing import Any

from odoo_migrator.config import Config, ConfigError, load_config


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


def check_configuration(config_path: str | Path | None = None) -> tuple[DoctorCheck, Config | None]:
    try:
        cfg = load_config(config_path)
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
    if not cfg.target.community_path:
        return DoctorCheck(
            name="target_source",
            passed=True,
            message="No target community path configured (optional for Phase 1)",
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


def check_offline_guarantee() -> DoctorCheck:
    # Ensure no network libraries are imported in sys.modules
    forbidden = ["requests", "httpx", "urllib.request", "openai"]
    imported = [pkg for pkg in forbidden if pkg in sys.modules]
    if imported:
        return DoctorCheck(
            name="offline_guarantee",
            passed=False,
            message=f"Forbidden network modules loaded: {', '.join(imported)}",
        )
    return DoctorCheck(
        name="offline_guarantee",
        passed=True,
        message="No network dependencies loaded. Tool is offline-ready.",
    )


def run_doctor(config_path: str | Path | None = None) -> DoctorReport:
    """Run all environment and health checks."""
    report = DoctorReport()
    report.checks.append(check_python_version())
    report.checks.extend(check_dependencies())

    config_check, cfg = check_configuration(config_path)
    report.checks.append(config_check)

    if cfg:
        report.checks.append(check_addons_paths(cfg))
        report.checks.append(check_target_source(cfg))
        report.checks.append(check_report_directory_writable(cfg))

    report.checks.append(check_offline_guarantee())
    return report
