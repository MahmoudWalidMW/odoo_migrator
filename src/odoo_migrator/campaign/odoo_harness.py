"""Fresh-install Odoo 19 runtime execution harness.

Launches local Odoo 19 against campaign-owned disposable databases using
`--stop-after-init`, `--no-http`, `--without-demo=all`, and isolated filestore.
"""

from dataclasses import dataclass, field
import os
from pathlib import Path
import signal
import subprocess
from typing import Any, Callable

from .config import CampaignConfig
from .db_manager import (
    DisposableDbManager,
    assert_disposable_db_name,
    format_disposable_db_name,
)


@dataclass
class OdooInstallAttemptResult:
    """Result of a single `odoo-bin -i` execution on a disposable database."""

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
    """Construct safe `shell=False` command list for `odoo-bin -i`."""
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

    # Append any stderr/stdout not written to `--logfile` (e.g. early argument/import crashes)
    combined_streams = "".join(part for part in (stdout_text, stderr_text) if part)
    if combined_streams.strip():
        existing = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        if combined_streams.strip() not in existing:
            with log_path.open("a", encoding="utf-8") as f:
                f.write("\n" + combined_streams)

    return exit_code, timed_out


class OdooRuntimeHarness:
    """Executes fresh Odoo 19 installations on disposable databases and verifies module states."""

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
