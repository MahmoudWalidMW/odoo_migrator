"""Configuration management for odoo-migrator."""

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import tomllib
from typing import Any


class ConfigError(Exception):
    """Raised when configuration is invalid or contains forbidden sections."""
    pass


@dataclass
class ProjectConfig:
    addons_paths: list[str] = field(default_factory=lambda: ["./custom_addons"])


@dataclass
class MigrationConfig:
    from_version: int = 16
    to_version: int = 19


@dataclass
class TargetConfig:
    community_path: str = ""
    enterprise_path: str | None = None
    edition: str = "auto"


@dataclass
class ScanConfig:
    include_tests: bool = True
    include_demo: bool = True
    include_vendor: bool = False
    include_description_assets: bool = False


@dataclass
class OutputConfig:
    json_report: str = ".odoo-migrator/report.json"


@dataclass
class Config:
    project: ProjectConfig = field(default_factory=ProjectConfig)
    migration: MigrationConfig = field(default_factory=MigrationConfig)
    target: TargetConfig = field(default_factory=TargetConfig)
    scan: ScanConfig = field(default_factory=ScanConfig)
    output: OutputConfig = field(default_factory=OutputConfig)

    @classmethod
    def default(cls) -> "Config":
        return cls()

    def validate(self) -> list[str]:
        """Validate configuration values and return a list of warning/error messages."""
        errors: list[str] = []
        if self.migration.from_version <= 0:
            errors.append("migration.from_version must be a positive integer.")
        if self.migration.to_version <= 0:
            errors.append("migration.to_version must be a positive integer.")
        if self.migration.from_version >= self.migration.to_version:
            errors.append(
                f"migration.from_version ({self.migration.from_version}) "
                f"must be strictly less than to_version ({self.migration.to_version})."
            )
        else:
            from odoo_migrator.rules.packs import SUPPORTED_MIGRATION_PAIRS

            if (self.migration.from_version, self.migration.to_version) not in SUPPORTED_MIGRATION_PAIRS:
                supported = ", ".join(f"{s}->{t}" for s, t in sorted(SUPPORTED_MIGRATION_PAIRS))
                errors.append(
                    f"Unsupported migration version pair {self.migration.from_version}->{self.migration.to_version}. "
                    f"Supported transitions: {supported}."
                )
        if not self.project.addons_paths:
            errors.append("project.addons_paths must not be empty.")
        if self.target.edition not in ("auto", "community", "enterprise"):
            errors.append(
                f"Invalid target.edition '{self.target.edition}'. Must be one of: auto, community, enterprise."
            )
        return errors


def load_config_from_dict(data: dict[str, Any]) -> Config:
    """Load Config from a dictionary, enforcing prohibited sections (no DB, no network)."""
    disallowed = {"database", "db", "network", "api", "ai", "openai"}
    found_disallowed = disallowed.intersection(data.keys())
    if found_disallowed:
        raise ConfigError(
            f"Prohibited configuration section(s) found: {sorted(found_disallowed)}. "
            "odoo-migrator does not support database or network runtime configuration."
        )

    cfg = Config()

    if "project" in data:
        p = data["project"]
        if "addons_paths" in p:
            paths = p["addons_paths"]
            if isinstance(paths, list):
                cfg.project.addons_paths = [str(x) for x in paths]

    if "migration" in data:
        m = data["migration"]
        if "from_version" in m:
            cfg.migration.from_version = int(m["from_version"])
        if "to_version" in m:
            cfg.migration.to_version = int(m["to_version"])

    if "target" in data:
        t = data["target"]
        if "community_path" in t:
            cfg.target.community_path = str(t["community_path"])
        if "enterprise_path" in t:
            cfg.target.enterprise_path = str(t["enterprise_path"]) if t["enterprise_path"] else None
        if "edition" in t and t["edition"]:
            cfg.target.edition = str(t["edition"]).strip().lower()

    if "scan" in data:
        s = data["scan"]
        if "include_tests" in s:
            cfg.scan.include_tests = bool(s["include_tests"])
        if "include_demo" in s:
            cfg.scan.include_demo = bool(s["include_demo"])
        if "include_vendor" in s:
            cfg.scan.include_vendor = bool(s["include_vendor"])
        if "include_description_assets" in s:
            cfg.scan.include_description_assets = bool(s["include_description_assets"])

    if "output" in data:
        o = data["output"]
        if "json_report" in o:
            cfg.output.json_report = str(o["json_report"])

    errors = cfg.validate()
    if errors:
        raise ConfigError("; ".join(errors))

    return cfg


def load_config(config_path: str | Path | None = None) -> Config:
    """Load configuration from a TOML file or return defaults if default file not found."""
    target_path: Path | None = None

    if config_path is not None:
        p = Path(config_path)
        if not p.exists():
            raise ConfigError(f"Config file not found: {config_path}")
        target_path = p
    else:
        for candidate in (Path(".odoo-migrator/odoo-migrator.toml"), Path("odoo-migrator.toml")):
            if candidate.exists():
                target_path = candidate
                break

    if target_path is None:
        return Config.default()

    try:
        content = target_path.read_text(encoding="utf-8")
        data = tomllib.loads(content)
    except Exception as e:
        if isinstance(e, ConfigError):
            raise
        raise ConfigError(f"Failed to parse TOML configuration from {target_path}: {e}") from e

    return load_config_from_dict(data)


def merge_cli_overrides(config: Config, args: Any) -> Config:
    """Merge CLI arguments (Namespace or dict) over loaded configuration."""
    def _get(key: str) -> Any:
        if isinstance(args, dict):
            return args.get(key)
        return getattr(args, key, None)

    if _get("from_version") is not None:
        config.migration.from_version = _get("from_version")
    if _get("to_version") is not None:
        config.migration.to_version = _get("to_version")
    if _get("addons_paths"):
        config.project.addons_paths = _get("addons_paths")
    if _get("community_path"):
        config.target.community_path = _get("community_path")
    if _get("enterprise_path"):
        config.target.enterprise_path = _get("enterprise_path")
    if _get("edition"):
        config.target.edition = str(_get("edition")).strip().lower()
    if _get("output_file"):
        config.output.json_report = _get("output_file")

    errors = config.validate()
    if errors:
        raise ConfigError("; ".join(errors))

    return config


def compute_config_fingerprint(config: Config) -> str:
    """
    Compute deterministic SHA-256 fingerprint for migration-relevant configuration.
    Includes versions, scope filters, and normalized addons paths.
    Excludes presentation/environment fields like output file path, terminal width, or formats.
    """
    normalized_paths = [
        str(Path(p).as_posix()) for p in sorted(config.project.addons_paths)
    ]
    data = {
        "from_version": config.migration.from_version,
        "to_version": config.migration.to_version,
        "addons_paths": normalized_paths,
        "include_tests": config.scan.include_tests,
        "include_demo": config.scan.include_demo,
        "include_vendor": config.scan.include_vendor,
        "include_description_assets": config.scan.include_description_assets,
    }
    serialized = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
