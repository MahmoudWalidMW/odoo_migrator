"""Unit tests for configuration module."""

from argparse import Namespace
from pathlib import Path
import pytest

from odoo_migrator.config import (
    Config,
    ConfigError,
    load_config,
    load_config_from_dict,
    merge_cli_overrides,
)


def test_default_config():
    cfg = Config.default()
    assert cfg.migration.from_version == 16
    assert cfg.migration.to_version == 19
    assert cfg.project.addons_paths == ["./custom_addons"]
    assert cfg.scan.include_tests is True
    assert cfg.scan.include_demo is True
    assert cfg.scan.include_vendor is False
    assert cfg.output.json_report == ".odoo-migrator/report.json"
    assert not cfg.validate()


def test_load_valid_toml(tmp_path: Path):
    toml_content = """
    [project]
    addons_paths = ["/opt/addons1", "/opt/addons2"]

    [migration]
    from_version = 16
    to_version = 19

    [target]
    community_path = "/opt/odoo19"
    enterprise_path = "/opt/enterprise19"

    [scan]
    include_tests = false
    include_demo = false
    include_vendor = true
    include_description_assets = true

    [output]
    json_report = "/tmp/report.json"
    """
    config_file = tmp_path / "odoo-migrator.toml"
    config_file.write_text(toml_content, encoding="utf-8")

    cfg = load_config(config_file)
    assert cfg.project.addons_paths == ["/opt/addons1", "/opt/addons2"]
    assert cfg.target.community_path == "/opt/odoo19"
    assert cfg.target.enterprise_path == "/opt/enterprise19"
    assert cfg.scan.include_tests is False
    assert cfg.scan.include_vendor is True
    assert cfg.output.json_report == "/tmp/report.json"


def test_prohibited_database_and_network_configs():
    with pytest.raises(ConfigError) as exc:
        load_config_from_dict({
            "database": {"host": "localhost", "port": 5432}
        })
    assert "Prohibited configuration section" in str(exc.value)

    with pytest.raises(ConfigError) as exc:
        load_config_from_dict({
            "network": {"enabled": True}
        })
    assert "Prohibited configuration section" in str(exc.value)


def test_cli_overrides():
    cfg = Config.default()
    args = Namespace(
        from_version=17,
        to_version=19,
        addons_paths=["/custom/path"],
        output_file="/custom/report.json",
    )
    merged = merge_cli_overrides(cfg, args)
    assert merged.migration.from_version == 17
    assert merged.migration.to_version == 19
    assert merged.project.addons_paths == ["/custom/path"]
    assert merged.output.json_report == "/custom/report.json"


def test_invalid_versions_rejected():
    with pytest.raises(ConfigError) as exc:
        load_config_from_dict({
            "migration": {"from_version": 19, "to_version": 16}
        })
    assert "must be strictly less than to_version" in str(exc.value)


def test_missing_explicit_config_file_raises():
    with pytest.raises(ConfigError) as exc:
        load_config("/non/existent/path/odoo-migrator.toml")
    assert "not found" in str(exc.value)


def test_unsupported_migration_version_pair_rejected(tmp_path):
    """Unsupported migration pairs like 13->19 or 16->20 must be rejected explicitly, while 14/15->17..19 work."""
    from odoo_migrator.analysis import run_migration_scan
    from odoo_migrator.config import Config, MigrationConfig, ProjectConfig
    from odoo_migrator.operations import default_index_cache_path

    for src, dst in ((13, 19), (14, 16), (16, 20)):
        cfg = Config(
            project=ProjectConfig(addons_paths=[str(tmp_path)]),
            migration=MigrationConfig(from_version=src, to_version=dst),
        )
        errors = cfg.validate()
        assert any("Unsupported migration version pair" in e for e in errors)
        with pytest.raises(ValueError, match="Unsupported migration version pair"):
            run_migration_scan(cfg)

    for src, dst in ((14, 17), (15, 18), (15, 19)):
        cfg_supported = Config(
            project=ProjectConfig(addons_paths=[str(tmp_path)]),
            migration=MigrationConfig(from_version=src, to_version=dst),
        )
        assert not cfg_supported.validate()

    cfg_ok = Config(project=ProjectConfig(addons_paths=[str(tmp_path)]))
    expected_cache = tmp_path / ".odoo-migrator" / "cache" / "target-v19-index.json"
    assert default_index_cache_path(cfg_ok, {"config": str(tmp_path / "odoo-migrator.toml")}) == expected_cache
