"""Disposable PostgreSQL database manager for fresh Odoo 19 installation tests.

Safety invariants:
1. Only database names matching `^odoorun_camp_[a-z0-9]{8}_it[0-9]{2}(_[a-z0-9_]+)?$`
   are ever created, queried, or dropped.
2. Every created database is recorded in `<campaign_dir>/created_databases.json`
   before `CREATE DATABASE` executes.
3. `drop_disposable_db` refuses to drop any database not matching BOTH the
   strict prefix regex AND this campaign's local `created_databases.json` ledger.
4. Existing customer databases are never modified, connected to, or dropped.
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Callable

from .config import CampaignEnvironmentConfig


DISPOSABLE_DB_REGEX = re.compile(r"^odoorun_camp_[a-z0-9]{8}_it[0-9]{2}(?:_[a-z0-9_]{1,24})?$")


def assert_disposable_db_name(db_name: str) -> None:
    """Raise PermissionError if `db_name` is not a valid campaign disposable DB name."""
    if not isinstance(db_name, str) or not DISPOSABLE_DB_REGEX.fullmatch(db_name):
        raise PermissionError(
            f"Refusing database operation on '{db_name}': name must match "
            f"strict disposable pattern '{DISPOSABLE_DB_REGEX.pattern}'."
        )


def format_disposable_db_name(campaign_id: str, iteration: int, suffix: str = "") -> str:
    clean_id = re.sub(r"[^a-z0-9]", "", campaign_id.lower())[:8].ljust(8, "0")
    clean_suffix = re.sub(r"[^a-z0-9_]", "_", suffix.lower()).strip("_")[:20]
    name = f"odoorun_camp_{clean_id}_it{int(iteration):02d}"
    if clean_suffix:
        name = f"{name}_{clean_suffix}"
    assert_disposable_db_name(name)
    return name


class DisposableDbManager:
    """Manages campaign-owned disposable PostgreSQL test databases via `psql`."""

    def __init__(
        self,
        campaign_dir: str | Path,
        env_cfg: CampaignEnvironmentConfig,
        runner: Callable[..., subprocess.CompletedProcess] | None = None,
    ) -> None:
        self.campaign_dir = Path(campaign_dir).resolve()
        self.env_cfg = env_cfg
        self.ledger_path = self.campaign_dir / "created_databases.json"
        self._runner = runner or subprocess.run

    def _pg_env(self) -> dict[str, str]:
        env = dict(os.environ)
        if self.env_cfg.db_password:
            env["PGPASSWORD"] = self.env_cfg.db_password
        return env

    def _psql_base_cmd(self, dbname: str = "postgres") -> list[str]:
        return [
            "psql",
            "-h",
            self.env_cfg.db_host,
            "-p",
            str(self.env_cfg.db_port),
            "-U",
            self.env_cfg.db_user,
            "-d",
            dbname,
            "-X",
            "-q",
            "-t",
            "-A",
            "-v",
            "ON_ERROR_STOP=1",
        ]

    def _load_ledger(self) -> dict[str, dict[str, Any]]:
        if not self.ledger_path.is_file():
            return {}
        return json.loads(self.ledger_path.read_text(encoding="utf-8"))

    def _save_ledger(self, ledger: dict[str, dict[str, Any]]) -> None:
        self.campaign_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True), encoding="utf-8")

    def is_owned_by_campaign(self, db_name: str) -> bool:
        try:
            assert_disposable_db_name(db_name)
        except PermissionError:
            return False
        ledger = self._load_ledger()
        return db_name in ledger

    def check_postgres_ready(self) -> tuple[bool, str]:
        """Verify local PostgreSQL connectivity and CREATEDB privilege without touching user DBs."""
        sql = "SELECT current_user, rolcreatedb, rolsuper FROM pg_roles WHERE rolname = current_user;"
        res = self._runner(
            self._psql_base_cmd("postgres") + ["-c", sql],
            env=self._pg_env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        if res.returncode != 0:
            return False, f"PostgreSQL connection check failed: {res.stderr.strip() or res.stdout.strip()}"
        line = res.stdout.strip().splitlines()[0] if res.stdout.strip() else ""
        parts = line.split("|")
        if len(parts) >= 3 and (parts[1] == "t" or parts[2] == "t"):
            return True, f"Connected as '{parts[0]}' with database creation privileges."
        return False, f"PostgreSQL user '{self.env_cfg.db_user}' lacks CREATEDB / SUPERUSER privilege."

    def database_exists(self, db_name: str) -> bool:
        assert_disposable_db_name(db_name)
        sql = f"SELECT 1 FROM pg_database WHERE datname = '{db_name}';"
        res = self._runner(
            self._psql_base_cmd("postgres") + ["-c", sql],
            env=self._pg_env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        return res.returncode == 0 and res.stdout.strip() == "1"

    def create_disposable_db(self, db_name: str) -> str:
        """Create a fresh campaign-owned disposable database after verifying no collision."""
        assert_disposable_db_name(db_name)
        if self.database_exists(db_name):
            raise FileExistsError(f"Disposable database '{db_name}' already exists; refusing to overwrite.")

        ledger = self._load_ledger()
        ledger[db_name] = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "dropped": False,
        }
        self._save_ledger(ledger)

        sql = f'CREATE DATABASE "{db_name}" ENCODING \'UNICODE\' TEMPLATE template0;'
        res = self._runner(
            self._psql_base_cmd("postgres") + ["-c", sql],
            env=self._pg_env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Failed to create disposable DB '{db_name}': {res.stderr.strip()}")
        return db_name

    def query_module_states(self, db_name: str, module_names: list[str]) -> dict[str, str]:
        """Read `ir_module_module.state` for the requested modules in a campaign-owned DB."""
        assert_disposable_db_name(db_name)
        if not self.is_owned_by_campaign(db_name):
            raise PermissionError(f"Database '{db_name}' is not recorded in this campaign's creation ledger.")
        if not module_names:
            return {}

        safe_names = [re.sub(r"[^a-zA-Z0-9_]", "", m) for m in module_names if m]
        quoted_list = ", ".join(f"'{m}'" for m in safe_names)
        sql = f"SELECT name, state FROM ir_module_module WHERE name IN ({quoted_list}) ORDER BY name;"
        res = self._runner(
            self._psql_base_cmd(db_name) + ["-c", sql],
            env=self._pg_env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        if res.returncode != 0:
            return {}

        states: dict[str, str] = {}
        for line in res.stdout.strip().splitlines():
            if "|" in line:
                mod, state = line.split("|", 1)
                states[mod.strip()] = state.strip()
        return states

    def drop_disposable_db(self, db_name: str) -> bool:
        """Drop a campaign-owned disposable database with dual regex + ledger verification."""
        assert_disposable_db_name(db_name)
        ledger = self._load_ledger()
        if db_name not in ledger:
            raise PermissionError(
                f"Refusing to drop database '{db_name}': not found in campaign creation ledger."
            )

        terminate_sql = (
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE datname = '{db_name}' AND pid <> pg_backend_pid();"
        )
        self._runner(
            self._psql_base_cmd("postgres") + ["-c", terminate_sql],
            env=self._pg_env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )

        drop_sql = f'DROP DATABASE IF EXISTS "{db_name}";'
        res = self._runner(
            self._psql_base_cmd("postgres") + ["-c", drop_sql],
            env=self._pg_env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Failed to drop disposable DB '{db_name}': {res.stderr.strip()}")

        ledger[db_name]["dropped"] = True
        ledger[db_name]["dropped_at"] = datetime.now(timezone.utc).isoformat()
        self._save_ledger(ledger)
        return True
