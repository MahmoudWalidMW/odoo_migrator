"""Fresh-install and module-test Odoo runtime execution harness (v17, v18, v19).

Stage 3/4 (Fresh Install):
  Launches target-version Odoo against a fresh disposable DB (`suffix="all"`) using
  `--stop-after-init`, `--no-http`, `--without-demo=all`, and isolated filestore.

Stage 5 (Odoo Module Test Validation):
  Creates a SECOND fresh disposable DB (`suffix="test"`) and launches target-version
  Odoo with `--test-enable`, `--test-tags=/mod1,/mod2,...`, demo data enabled
  (no `--without-demo=all`), and an ephemeral local HTTP port so both `at_install`
  and `post_install` (including `HttpCase`) tests execute as closely as practical to
  Odoo.sh Development builds.
"""

from dataclasses import dataclass, field
from enum import StrEnum
import os
from pathlib import Path
import signal
import socket
import subprocess
from typing import Any, Callable

from .config import CampaignConfig
from .db_manager import (
    DisposableDbManager,
    assert_disposable_db_name,
    format_disposable_db_name,
)
from .log_parser import OdooTestLogSummary, parse_odoo_test_log


class ModuleTestValidationStatus(StrEnum):
    """Per-module test validation status (distinct from module installation status)."""

    INSTALLATION_PASSED = "INSTALLATION_PASSED"
    MODULE_TESTS_PASSED = "MODULE_TESTS_PASSED"
    MODULE_TESTS_FAILED = "MODULE_TESTS_FAILED"
    NO_TESTS_FOUND = "NO_TESTS_FOUND"
    TESTS_NOT_RUN = "TESTS_NOT_RUN"


@dataclass
class OdooInstallAttemptResult:
    """Result of a single `odoo-bin -i` fresh installation execution on a disposable database."""

    db_name: str
    requested_modules: list[str]
    exit_code: int
    timed_out: bool
    log_path: str
    module_states: dict[str, str] = field(default_factory=dict)
    verified_installed: list[str] = field(default_factory=list)
    failed_modules: list[str] = field(default_factory=list)
    db_dropped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "db_name": self.db_name,
            "requested_modules": list(self.requested_modules),
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "log_path": self.log_path,
            "module_states": dict(self.module_states),
            "verified_installed": list(self.verified_installed),
            "failed_modules": list(self.failed_modules),
            "db_dropped": self.db_dropped,
        }


@dataclass
class OdooTestAttemptResult:
    """Result of a Stage 5 `odoo-bin -i --test-enable` run on a second disposable database."""

    db_name: str
    requested_modules: list[str]
    test_tags: str
    exit_code: int
    timed_out: bool
    log_path: str
    module_states: dict[str, str] = field(default_factory=dict)
    total_tests_run: int = 0
    at_install_tests_run: int = 0
    post_install_tests_run: int = 0
    total_failures: int = 0
    total_errors: int = 0
    total_skipped: int = 0
    per_module_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    module_test_statuses: dict[str, str] = field(default_factory=dict)
    passed_test_modules: list[str] = field(default_factory=list)
    failed_test_modules: list[str] = field(default_factory=list)
    no_tests_found_modules: list[str] = field(default_factory=list)
    tests_not_run_modules: list[str] = field(default_factory=list)
    db_dropped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "db_name": self.db_name,
            "requested_modules": list(self.requested_modules),
            "test_tags": self.test_tags,
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "log_path": self.log_path,
            "module_states": dict(self.module_states),
            "total_tests_run": self.total_tests_run,
            "at_install_tests_run": self.at_install_tests_run,
            "post_install_tests_run": self.post_install_tests_run,
            "total_failures": self.total_failures,
            "total_errors": self.total_errors,
            "total_skipped": self.total_skipped,
            "per_module_results": dict(self.per_module_results),
            "module_test_statuses": dict(self.module_test_statuses),
            "passed_test_modules": list(self.passed_test_modules),
            "failed_test_modules": list(self.failed_test_modules),
            "no_tests_found_modules": list(self.no_tests_found_modules),
            "tests_not_run_modules": list(self.tests_not_run_modules),
            "db_dropped": self.db_dropped,
        }


def _allocate_ephemeral_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def build_odoo_addons_path_arg(config: CampaignConfig) -> str:
    """Build comma-separated `--addons-path` combining Community, Enterprise, and working copy."""
    paths: list[str] = []
    if config.env.community_path:
        c_root = Path(config.env.community_path).resolve()
        if (c_root / "addons").is_dir():
            paths.append(str(c_root / "addons"))
        if (c_root / "odoo" / "addons").is_dir():
            paths.append(str(c_root / "odoo" / "addons"))
        if not paths:
            paths.append(str(c_root))
    if config.env.enterprise_path:
        e_root = Path(config.env.enterprise_path).resolve()
        if e_root.is_dir():
            paths.append(str(e_root))
    paths.append(str(config.working_addons_dir.resolve()))
    return ",".join(paths)


def build_odoo_install_command(
    config: CampaignConfig,
    db_name: str,
    modules: list[str],
    log_path: Path,
    filestore_dir: Path,
) -> list[str]:
    """Construct safe `shell=False` command list for Stage 3/4 fresh `odoo-bin -i`."""
    assert_disposable_db_name(db_name)
    if not modules:
        raise ValueError("Cannot build Odoo install command with empty module list")
    env = config.env
    cmd = [
        os.path.abspath(env.python_bin),
        str(Path(env.odoo_bin).resolve()),
        f"--addons-path={build_odoo_addons_path_arg(config)}",
        "-d",
        db_name,
        "-i",
        ",".join(modules),
        "--stop-after-init",
        "--without-demo=all",
        "--no-http",
        "--workers=0",
        "--max-cron-threads=0",
        f"--db_host={env.db_host}",
        f"--db_port={env.db_port}",
        f"--db_user={env.db_user}",
        f"--db_password={env.db_password}",
        f"--data-dir={filestore_dir.resolve()}",
        f"--logfile={log_path.resolve()}",
        "--log-level=info",
    ]
    return cmd


def build_odoo_test_command(
    config: CampaignConfig,
    db_name: str,
    modules: list[str],
    log_path: Path,
    filestore_dir: Path,
    http_port: int | None = None,
) -> list[str]:
    """Construct safe `shell=False` command list for Stage 5 Odoo module test validation.

    Matches Odoo.sh Development build testing behavior as closely as practical:
    - Installs modules on a fresh disposable database with demo data enabled (never `--without-demo=all`).
    - Enables `--test-enable` and scopes execution to custom modules via `--test-tags=/mod1,/mod2,...`.
    - Enables local loopback HTTP server on an ephemeral port (`--http-interface=127.0.0.1`, `--http-port=<port>`)
      so both `at_install` and `post_install` (including `HttpCase`) tests execute cleanly.
    """
    assert_disposable_db_name(db_name)
    if not modules:
        raise ValueError("Cannot build Odoo test command with empty module list")
    env = config.env
    port = http_port if http_port is not None else _allocate_ephemeral_port()
    test_tags = ",".join(f"/{m}" for m in modules)
    cmd = [
        os.path.abspath(env.python_bin),
        str(Path(env.odoo_bin).resolve()),
        f"--addons-path={build_odoo_addons_path_arg(config)}",
        "-d",
        db_name,
        "-i",
        ",".join(modules),
        "--test-enable",
        f"--test-tags={test_tags}",
        "--stop-after-init",
        "--http-interface=127.0.0.1",
        f"--http-port={port}",
        "--workers=0",
        "--max-cron-threads=0",
        f"--db_host={env.db_host}",
        f"--db_port={env.db_port}",
        f"--db_user={env.db_user}",
        f"--db_password={env.db_password}",
        f"--data-dir={filestore_dir.resolve()}",
        f"--logfile={log_path.resolve()}",
        "--log-level=info",
    ]
    return cmd


def _default_odoo_process_runner(
    cmd: list[str],
    timeout_sec: int,
    log_path: Path,
) -> tuple[int, bool]:
    """Run `odoo-bin` in a dedicated process group and terminate cleanly on timeout."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    timed_out = False
    try:
        stdout_text, stderr_text = proc.communicate(timeout=timeout_sec)
        exit_code = proc.returncode or 0
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            pass
        try:
            stdout_text, stderr_text = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                pass
            stdout_text, stderr_text = proc.communicate()
        exit_code = 124

    combined_streams = "".join(part for part in (stdout_text, stderr_text) if part)
    if combined_streams.strip():
        existing = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        if combined_streams.strip() not in existing:
            with log_path.open("a", encoding="utf-8") as f:
                f.write("\n" + combined_streams)

    return exit_code, timed_out


class OdooRuntimeHarness:
    """Executes fresh Odoo installations and Stage 5 module test runs on disposable databases."""

    def __init__(
        self,
        config: CampaignConfig,
        db_manager: DisposableDbManager,
        process_runner: Callable[[list[str], int, Path], tuple[int, bool]] | None = None,
    ) -> None:
        self.config = config
        self.db_manager = db_manager
        self._process_runner = process_runner or _default_odoo_process_runner

    def run_install_attempt(
        self,
        iteration: int,
        modules: list[str],
        log_dir: Path,
        suffix: str = "all",
        keep_db: bool = False,
        log_error_checker: Callable[[Path, str], bool] | None = None,
    ) -> OdooInstallAttemptResult:
        """Create a disposable DB, run `odoo-bin -i`, query `ir_module_module`, and drop DB."""
        db_name = format_disposable_db_name(self.config.campaign_id, iteration, suffix=suffix)
        log_path = (log_dir / f"{db_name}.log").resolve()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        filestore_dir = Path(self.config.campaign_dir).resolve() / "filestore" / db_name
        filestore_dir.mkdir(parents=True, exist_ok=True)

        self.db_manager.create_disposable_db(db_name)
        db_dropped = False
        try:
            cmd = build_odoo_install_command(
                self.config,
                db_name=db_name,
                modules=modules,
                log_path=log_path,
                filestore_dir=filestore_dir,
            )
            exit_code, timed_out = self._process_runner(
                cmd,
                self.config.env.install_timeout_sec,
                log_path,
            )
            states = self.db_manager.query_module_states(db_name, modules)
        finally:
            if not keep_db:
                db_dropped = self.db_manager.drop_disposable_db(db_name)

        verified: list[str] = []
        failed: list[str] = []
        for mod in modules:
            state = states.get(mod, "missing")
            has_log_err = log_error_checker(log_path, mod) if log_error_checker else False
            if state == "installed" and not timed_out and exit_code == 0 and not has_log_err:
                verified.append(mod)
            else:
                failed.append(mod)

        return OdooInstallAttemptResult(
            db_name=db_name,
            requested_modules=list(modules),
            exit_code=exit_code,
            timed_out=timed_out,
            log_path=str(log_path),
            module_states=states,
            verified_installed=verified,
            failed_modules=failed,
            db_dropped=db_dropped,
        )

    def run_test_attempt(
        self,
        iteration: int,
        modules: list[str],
        log_dir: Path,
        modules_with_discovered_tests: set[str] | None = None,
        suffix: str = "test",
        keep_db: bool = False,
    ) -> tuple[OdooTestAttemptResult, OdooTestLogSummary]:
        """Create a SECOND disposable DB, run `odoo-bin -i --test-enable`, and evaluate module test results."""
        db_name = format_disposable_db_name(self.config.campaign_id, iteration, suffix=suffix)
        log_path = (log_dir / f"{db_name}.log").resolve()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        filestore_dir = Path(self.config.campaign_dir).resolve() / "filestore" / db_name
        filestore_dir.mkdir(parents=True, exist_ok=True)
        test_tags = ",".join(f"/{m}" for m in modules)

        self.db_manager.create_disposable_db(db_name)
        db_dropped = False
        try:
            cmd = build_odoo_test_command(
                self.config,
                db_name=db_name,
                modules=modules,
                log_path=log_path,
                filestore_dir=filestore_dir,
            )
            exit_code, timed_out = self._process_runner(
                cmd,
                self.config.env.install_timeout_sec,
                log_path,
            )
            states = self.db_manager.query_module_states(db_name, modules)
        finally:
            if not keep_db:
                db_dropped = self.db_manager.drop_disposable_db(db_name)

        log_summary = parse_odoo_test_log(
            log_path=log_path,
            custom_modules=modules,
            working_addons_dir=self.config.working_addons_dir,
            community_path=self.config.env.community_path,
            enterprise_path=self.config.env.enterprise_path,
        )

        has_tests_set = set(modules_with_discovered_tests or set())
        runner_failed = timed_out or exit_code != 0 or log_summary.runner_reported_failure
        any_module_attributed_failure = any(
            (rec.failures > 0 or rec.errors > 0) for rec in log_summary.per_module.values()
        )

        mod_statuses: dict[str, str] = {}
        passed_mods: list[str] = []
        failed_mods: list[str] = []
        no_tests_mods: list[str] = []
        not_run_mods: list[str] = []

        for mod in modules:
            rec = log_summary.per_module.get(mod)
            tests_run = rec.tests_run if rec else 0
            failures = rec.failures if rec else 0
            errors = rec.errors if rec else 0
            db_state = states.get(mod, "missing")

            if failures > 0 or errors > 0:
                st = ModuleTestValidationStatus.MODULE_TESTS_FAILED
                failed_mods.append(mod)
            elif db_state != "installed" or timed_out:
                if tests_run > 0:
                    st = ModuleTestValidationStatus.MODULE_TESTS_FAILED
                    failed_mods.append(mod)
                else:
                    st = ModuleTestValidationStatus.TESTS_NOT_RUN
                    not_run_mods.append(mod)
            elif runner_failed and not any_module_attributed_failure:
                # Runner exited non-zero without a specific module test failure line
                if tests_run > 0:
                    st = ModuleTestValidationStatus.MODULE_TESTS_FAILED
                    failed_mods.append(mod)
                else:
                    st = ModuleTestValidationStatus.TESTS_NOT_RUN
                    not_run_mods.append(mod)
            elif tests_run > 0:
                st = ModuleTestValidationStatus.MODULE_TESTS_PASSED
                passed_mods.append(mod)
            else:
                # tests_run == 0
                if mod in has_tests_set:
                    # Module has test_*.py files on disk, but 0 tests executed -> never claim passed or NO_TESTS_FOUND!
                    st = ModuleTestValidationStatus.TESTS_NOT_RUN
                    not_run_mods.append(mod)
                else:
                    st = ModuleTestValidationStatus.NO_TESTS_FOUND
                    no_tests_mods.append(mod)

            mod_statuses[mod] = str(st.value)

        attempt = OdooTestAttemptResult(
            db_name=db_name,
            requested_modules=list(modules),
            test_tags=test_tags,
            exit_code=exit_code,
            timed_out=timed_out,
            log_path=str(log_path),
            module_states=states,
            total_tests_run=log_summary.total_tests_run,
            at_install_tests_run=log_summary.at_install_tests_run,
            post_install_tests_run=log_summary.post_install_tests_run,
            total_failures=log_summary.total_failures,
            total_errors=log_summary.total_errors,
            total_skipped=log_summary.total_skipped,
            per_module_results={k: v.to_dict() for k, v in sorted(log_summary.per_module.items())},
            module_test_statuses=mod_statuses,
            passed_test_modules=passed_mods,
            failed_test_modules=failed_mods,
            no_tests_found_modules=no_tests_mods,
            tests_not_run_modules=not_run_mods,
            db_dropped=db_dropped,
        )
        return attempt, log_summary
