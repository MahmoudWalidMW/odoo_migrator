"""One-time local Odoo/PostgreSQL environment configuration with multi-version registry.

Stored outside the offline core's `odoo-migrator.toml` so `config.py` never
accepts database sections (`ARCH-001`).

Supports a per-version registry (`[versions.16]`, `[versions.17]`, `[versions.18]`, `[versions.19]`)
so `odoo-migrator campaign run --addons-path <path> --from <src> --to <dst>`
dynamically selects the exact target Odoo executable, Python venv, Community/Enterprise
paths, target index cache, and Odoo `.conf`.
"""

import configparser
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import tomllib
from typing import Any


DEFAULT_CAMPAIGN_ENV_PATH = Path(".odoo-migrator/campaign_env.toml")
DEFAULT_CAMPAIGNS_ROOT = Path(".odoo-migrator/campaigns")


@dataclass
class OdooVersionEnvironment:
    """Installed local environment paths for a specific Odoo major version (e.g. 17, 18, 19)."""

    version: int
    community_path: str = ""
    enterprise_path: str = ""
    odoo_bin: str = ""
    python_bin: str = ""
    odoo_conf: str = ""

    def validate(self) -> list[str]:
        errors: list[str] = []
        prefix = f"Odoo {self.version}"
        if not self.community_path or not Path(self.community_path).is_dir():
            errors.append(f"{prefix}: community_path does not exist or is not a directory: '{self.community_path}'")
        if self.enterprise_path and not Path(self.enterprise_path).is_dir():
            errors.append(f"{prefix}: enterprise_path does not exist or is not a directory: '{self.enterprise_path}'")
        if not self.odoo_bin or not Path(self.odoo_bin).is_file():
            errors.append(f"{prefix}: odoo_bin does not exist or is not a file: '{self.odoo_bin}'")
        if not self.python_bin or not Path(self.python_bin).is_file():
            errors.append(f"{prefix}: python_bin does not exist or is not a file: '{self.python_bin}'")
        if self.odoo_conf and not Path(self.odoo_conf).is_file():
            errors.append(f"{prefix}: odoo_conf does not exist or is not a file: '{self.odoo_conf}'")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": int(self.version),
            "community_path": self.community_path,
            "enterprise_path": self.enterprise_path,
            "odoo_bin": self.odoo_bin,
            "python_bin": self.python_bin,
            "odoo_conf": self.odoo_conf,
        }

    @classmethod
    def from_dict(cls, version: int, data: dict[str, Any]) -> "OdooVersionEnvironment":
        return cls(
            version=int(version),
            community_path=str(data.get("community_path", "")),
            enterprise_path=str(data.get("enterprise_path", "")),
            odoo_bin=str(data.get("odoo_bin", "")),
            python_bin=str(data.get("python_bin", "")),
            odoo_conf=str(data.get("odoo_conf", "")),
        )


@dataclass
class CampaignEnvironmentConfig:
    """Reusable local Odoo version registry + PostgreSQL configuration."""

    community_path: str = ""
    enterprise_path: str = ""
    odoo_bin: str = ""
    python_bin: str = ""
    odoo_conf: str = ""
    db_host: str = "localhost"
    db_port: int = 5432
    db_user: str = "admin"
    db_password: str = "admin"
    from_version: int = 16
    to_version: int = 19
    install_timeout_sec: int = 600
    max_iterations: int = 10
    versions: dict[int, OdooVersionEnvironment] = field(default_factory=dict)

    def get_version_env(self, target_version: int) -> OdooVersionEnvironment:
        """Resolve the local Odoo installation for `target_version` from the registry."""
        ver = int(target_version)
        if ver in self.versions:
            return self.versions[ver]
        if ver == int(self.to_version) and (self.community_path or self.odoo_bin or self.python_bin):
            return OdooVersionEnvironment(
                version=ver,
                community_path=self.community_path,
                enterprise_path=self.enterprise_path,
                odoo_bin=self.odoo_bin,
                python_bin=self.python_bin,
                odoo_conf=self.odoo_conf,
            )
        configured = sorted(self.versions.keys())
        raise ValueError(
            f"Target Odoo version {ver} is not configured in the local version registry. "
            f"Configured versions: {configured or 'none'}. "
            f"Run 'odoo-migrator campaign setup --discover-root <odoo_versions_dir>' or register v{ver}."
        )

    def for_transition(self, from_version: int, to_version: int) -> "CampaignEnvironmentConfig":
        """Return a CampaignEnvironmentConfig bound to the selected `(from_version, to_version)` pair."""
        from odoo_migrator.rules.packs import SUPPORTED_MIGRATION_PAIRS

        pair = (int(from_version), int(to_version))
        if pair not in SUPPORTED_MIGRATION_PAIRS:
            supported = ", ".join(f"{s}->{t}" for s, t in sorted(SUPPORTED_MIGRATION_PAIRS))
            raise ValueError(
                f"Unsupported migration version pair {pair[0]}->{pair[1]}. "
                f"Supported transitions: {supported}."
            )
        ver_env = self.get_version_env(pair[1])
        return CampaignEnvironmentConfig(
            community_path=ver_env.community_path,
            enterprise_path=ver_env.enterprise_path,
            odoo_bin=ver_env.odoo_bin,
            python_bin=ver_env.python_bin,
            odoo_conf=ver_env.odoo_conf,
            db_host=self.db_host,
            db_port=self.db_port,
            db_user=self.db_user,
            db_password=self.db_password,
            from_version=pair[0],
            to_version=pair[1],
            install_timeout_sec=self.install_timeout_sec,
            max_iterations=self.max_iterations,
            versions={k: OdooVersionEnvironment.from_dict(k, v.to_dict()) for k, v in self.versions.items()},
        )

    def validate(self, target_version: int | None = None) -> list[str]:
        errors: list[str] = []
        if self.db_port <= 0:
            errors.append("db_port must be a positive integer")
        if not self.db_user.strip():
            errors.append("db_user must not be empty")
        if self.max_iterations <= 0:
            errors.append("max_iterations must be >= 1")
        if self.install_timeout_sec <= 0:
            errors.append("install_timeout_sec must be >= 1")

        if target_version is not None:
            try:
                ver_env = self.get_version_env(target_version)
                errors.extend(ver_env.validate())
            except ValueError as exc:
                errors.append(str(exc))
        elif self.versions:
            for ver in sorted(self.versions.keys()):
                errors.extend(self.versions[ver].validate())
        else:
            fallback = OdooVersionEnvironment(
                version=self.to_version,
                community_path=self.community_path,
                enterprise_path=self.enterprise_path,
                odoo_bin=self.odoo_bin,
                python_bin=self.python_bin,
                odoo_conf=self.odoo_conf,
            )
            errors.extend(fallback.validate())
        return errors

    def to_toml(self) -> str:
        lines = [
            "[odoo]",
            f"community_path = {json.dumps(self.community_path)}",
            f"enterprise_path = {json.dumps(self.enterprise_path)}",
            f"odoo_bin = {json.dumps(self.odoo_bin)}",
            f"python_bin = {json.dumps(self.python_bin)}",
            f"odoo_conf = {json.dumps(self.odoo_conf)}",
            f"from_version = {int(self.from_version)}",
            f"to_version = {int(self.to_version)}",
            f"install_timeout_sec = {int(self.install_timeout_sec)}",
            f"max_iterations = {int(self.max_iterations)}",
            "",
            "[postgres]",
            f"db_host = {json.dumps(self.db_host)}",
            f"db_port = {int(self.db_port)}",
            f"db_user = {json.dumps(self.db_user)}",
            f"db_password = {json.dumps(self.db_password)}",
            "",
        ]
        for ver in sorted(self.versions.keys()):
            v_env = self.versions[ver]
            lines.extend(
                [
                    f"[versions.{ver}]",
                    f"community_path = {json.dumps(v_env.community_path)}",
                    f"enterprise_path = {json.dumps(v_env.enterprise_path)}",
                    f"odoo_bin = {json.dumps(v_env.odoo_bin)}",
                    f"python_bin = {json.dumps(v_env.python_bin)}",
                    f"odoo_conf = {json.dumps(v_env.odoo_conf)}",
                    "",
                ]
            )
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "community_path": self.community_path,
            "enterprise_path": self.enterprise_path,
            "odoo_bin": self.odoo_bin,
            "python_bin": self.python_bin,
            "odoo_conf": self.odoo_conf,
            "db_host": self.db_host,
            "db_port": self.db_port,
            "db_user": self.db_user,
            "db_password": self.db_password,
            "from_version": self.from_version,
            "to_version": self.to_version,
            "install_timeout_sec": self.install_timeout_sec,
            "max_iterations": self.max_iterations,
            "versions": {str(k): v.to_dict() for k, v in sorted(self.versions.items())},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CampaignEnvironmentConfig":
        odoo = data.get("odoo", data)
        pg = data.get("postgres", data)
        raw_versions = data.get("versions", {}) or {}
        parsed_versions: dict[int, OdooVersionEnvironment] = {}
        for k, v in raw_versions.items():
            if isinstance(v, dict):
                ver_int = int(k)
                parsed_versions[ver_int] = OdooVersionEnvironment.from_dict(ver_int, v)

        to_ver = int(odoo.get("to_version", 19))
        comm = str(odoo.get("community_path", ""))
        ent = str(odoo.get("enterprise_path", ""))
        obin = str(odoo.get("odoo_bin", ""))
        pybin = str(odoo.get("python_bin", ""))
        oconf = str(odoo.get("odoo_conf", ""))

        if (comm or obin or pybin) and to_ver not in parsed_versions:
            parsed_versions[to_ver] = OdooVersionEnvironment(
                version=to_ver,
                community_path=comm,
                enterprise_path=ent,
                odoo_bin=obin,
                python_bin=pybin,
                odoo_conf=oconf,
            )
        elif to_ver in parsed_versions and not comm:
            v_default = parsed_versions[to_ver]
            comm = v_default.community_path
            ent = v_default.enterprise_path
            obin = v_default.odoo_bin
            pybin = v_default.python_bin
            oconf = v_default.odoo_conf

        return cls(
            community_path=comm,
            enterprise_path=ent,
            odoo_bin=obin,
            python_bin=pybin,
            odoo_conf=oconf,
            from_version=int(odoo.get("from_version", 16)),
            to_version=to_ver,
            install_timeout_sec=int(odoo.get("install_timeout_sec", 600)),
            max_iterations=int(odoo.get("max_iterations", 10)),
            db_host=str(pg.get("db_host", "localhost")),
            db_port=int(pg.get("db_port", 5432)),
            db_user=str(pg.get("db_user", "admin")),
            db_password=str(pg.get("db_password", "admin")),
            versions=parsed_versions,
        )

    @classmethod
    def from_odoo_conf(
        cls,
        odoo_conf_path: str | Path,
        python_bin: str | Path | None = None,
        odoo_bin: str | Path | None = None,
        community_path: str | Path | None = None,
        enterprise_path: str | Path | None = None,
        target_version: int = 19,
    ) -> "CampaignEnvironmentConfig":
        """Extract PostgreSQL & Odoo paths from an existing Odoo `.conf` file."""
        parser = configparser.ConfigParser()
        conf_file = Path(odoo_conf_path).resolve()
        if not conf_file.is_file():
            raise FileNotFoundError(f"Odoo config file not found: {conf_file}")
        parser.read(conf_file, encoding="utf-8")
        opts = parser["options"] if "options" in parser else {}

        raw_addons = [p.strip() for p in opts.get("addons_path", "").split(",") if p.strip()]
        inferred_comm = str(community_path or "")
        inferred_ent = str(enterprise_path or "")
        for p in raw_addons:
            path_obj = Path(p)
            if not inferred_comm and path_obj.name == "addons" and (path_obj.parent / "odoo-bin").is_file():
                inferred_comm = str(path_obj.parent.resolve())
            elif not inferred_ent and "enterprise" in path_obj.name.lower():
                inferred_ent = str(path_obj.resolve())

        inferred_odoo_bin = str(odoo_bin or "")
        if not inferred_odoo_bin and inferred_comm:
            candidate_bin = Path(inferred_comm) / "odoo-bin"
            if candidate_bin.is_file():
                inferred_odoo_bin = str(candidate_bin.resolve())

        inferred_py = os.path.abspath(str(python_bin)) if python_bin else ""
        if not inferred_py and inferred_comm:
            for venv_candidate in (
                Path(inferred_comm).parent / f"venv{target_version}" / "bin" / "python",
                Path(inferred_comm).parent / "venv19" / "bin" / "python",
                Path(inferred_comm).parent / ".venv" / "bin" / "python",
            ):
                if venv_candidate.is_file():
                    inferred_py = os.path.abspath(str(venv_candidate))
                    break

        ver_env = OdooVersionEnvironment(
            version=int(target_version),
            community_path=inferred_comm,
            enterprise_path=inferred_ent,
            odoo_bin=inferred_odoo_bin,
            python_bin=inferred_py,
            odoo_conf=str(conf_file),
        )
        return cls(
            community_path=inferred_comm,
            enterprise_path=inferred_ent,
            odoo_bin=inferred_odoo_bin,
            python_bin=inferred_py,
            odoo_conf=str(conf_file),
            to_version=int(target_version),
            db_host=str(opts.get("db_host", "localhost") or "localhost"),
            db_port=int(opts.get("db_port", 5432) or 5432),
            db_user=str(opts.get("db_user", "admin") or "admin"),
            db_password=str(opts.get("db_password", "admin") or "admin"),
            versions={int(target_version): ver_env},
        )

    @classmethod
    def discover_from_versions_root(
        cls,
        versions_root: str | Path,
        default_to_version: int = 19,
    ) -> "CampaignEnvironmentConfig":
        """Auto-discover installed Odoo versions (16, 17, 18, 19) under a directory like `odoo_versions/`."""
        root = Path(versions_root).resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Odoo versions root directory not found: {root}")

        discovered: dict[int, OdooVersionEnvironment] = {}
        db_host, db_port, db_user, db_password = "localhost", 5432, "admin", "admin"

        for ver in (16, 17, 18, 19):
            v_dir = root / f"v{ver}"
            if not v_dir.is_dir():
                continue
            comm = v_dir / f"odoo{ver}"
            ent = v_dir / f"enterprise-{ver}.0"
            obin = comm / "odoo-bin"
            pybin = v_dir / f"venv{ver}" / "bin" / "python"
            conf_dir = v_dir / "conf"
            conf_files = sorted(conf_dir.glob("*.conf")) if conf_dir.is_dir() else []
            first_conf = str(conf_files[0].resolve()) if conf_files else ""

            if first_conf:
                try:
                    parser = configparser.ConfigParser()
                    parser.read(first_conf, encoding="utf-8")
                    if "options" in parser:
                        opts = parser["options"]
                        db_host = str(opts.get("db_host", db_host) or db_host)
                        db_port = int(opts.get("db_port", db_port) or db_port)
                        db_user = str(opts.get("db_user", db_user) or db_user)
                        db_password = str(opts.get("db_password", db_password) or db_password)
                except Exception:
                    pass

            if comm.is_dir() and obin.is_file() and pybin.is_file():
                discovered[ver] = OdooVersionEnvironment(
                    version=ver,
                    community_path=str(comm.resolve()),
                    enterprise_path=str(ent.resolve()) if ent.is_dir() else "",
                    odoo_bin=str(obin.resolve()),
                    python_bin=os.path.abspath(str(pybin)),
                    odoo_conf=first_conf,
                )

        if not discovered:
            raise ValueError(f"No valid Odoo version installations discovered under {root}")

        primary = discovered.get(default_to_version) or discovered[max(discovered.keys())]
        return cls(
            community_path=primary.community_path,
            enterprise_path=primary.enterprise_path,
            odoo_bin=primary.odoo_bin,
            python_bin=primary.python_bin,
            odoo_conf=primary.odoo_conf,
            from_version=16,
            to_version=primary.version,
            db_host=db_host,
            db_port=db_port,
            db_user=db_user,
            db_password=db_password,
            versions=discovered,
        )


def save_campaign_env(
    env_cfg: CampaignEnvironmentConfig,
    path: str | Path = DEFAULT_CAMPAIGN_ENV_PATH,
) -> Path:
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(env_cfg.to_toml(), encoding="utf-8")
    return target


def load_campaign_env(path: str | Path = DEFAULT_CAMPAIGN_ENV_PATH) -> CampaignEnvironmentConfig:
    target = Path(path).resolve()
    if not target.is_file():
        raise FileNotFoundError(
            f"Campaign environment config not found at {target}. "
            "Run 'odoo-migrator campaign setup' once first."
        )
    data = tomllib.loads(target.read_text(encoding="utf-8"))
    return CampaignEnvironmentConfig.from_dict(data)


@dataclass
class CampaignConfig:
    """Resolved configuration for a single project migration campaign."""

    campaign_id: str
    customer_addons_path: str
    campaign_dir: str
    env: CampaignEnvironmentConfig

    @property
    def baseline_addons_dir(self) -> Path:
        return Path(self.campaign_dir) / "baseline_addons"

    @property
    def working_addons_dir(self) -> Path:
        return Path(self.campaign_dir) / "working_addons"

    @property
    def migrator_config_path(self) -> Path:
        return Path(self.campaign_dir) / "odoo-migrator.toml"

    @property
    def index_cache_path(self) -> Path:
        return Path(self.campaign_dir).parent / "cache" / f"target-v{self.env.to_version}-index.json"

    def to_dict(self) -> dict[str, Any]:
        return {
            "campaign_id": self.campaign_id,
            "customer_addons_path": self.customer_addons_path,
            "campaign_dir": self.campaign_dir,
            "env": self.env.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CampaignConfig":
        return cls(
            campaign_id=str(data["campaign_id"]),
            customer_addons_path=str(data["customer_addons_path"]),
            campaign_dir=str(data["campaign_dir"]),
            env=CampaignEnvironmentConfig.from_dict(data["env"]),
        )
