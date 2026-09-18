"""Unit tests for doctor health inspection checks."""

from pathlib import Path
from odoo_migrator.config import Config
from odoo_migrator.doctor import (
    check_addons_paths,
    check_dependencies,
    check_offline_guarantee,
    check_python_version,
    check_report_directory_writable,
    check_target_source,
    run_doctor,
)


def test_doctor_python_version():
    res = check_python_version()
    assert res.passed is True
    assert "3." in res.message


def test_doctor_dependencies():
    checks = check_dependencies()
    names = [c.name for c in checks]
    assert "lxml" in names
    assert "libcst" in names
    assert all(c.passed for c in checks)


def test_doctor_addons_paths(tmp_path: Path):
    cfg = Config.default()
    cfg.project.addons_paths = [str(tmp_path)]
    res = check_addons_paths(cfg)
    assert res.passed is True

    cfg.project.addons_paths = [str(tmp_path / "missing")]
    res_bad = check_addons_paths(cfg)
    assert res_bad.passed is False


def test_doctor_target_source(tmp_path: Path):
    cfg = Config.default()
    cfg.target.community_path = ""
    assert check_target_source(cfg).passed is True

    cfg.target.community_path = str(tmp_path)
    assert check_target_source(cfg).passed is True

    cfg.target.community_path = str(tmp_path / "missing")
    assert check_target_source(cfg).passed is False


def test_doctor_report_dir_writable(tmp_path: Path):
    cfg = Config.default()
    cfg.output.json_report = str(tmp_path / "sub" / "report.json")
    res = check_report_directory_writable(cfg)
    assert res.passed is True


def test_doctor_offline_guarantee():
    res = check_offline_guarantee()
    assert res.passed is True


def test_run_doctor_healthy(tmp_path: Path):
    config_file = tmp_path / "odoo-migrator.toml"
    config_file.write_text(f"""
    [project]
    addons_paths = ["{tmp_path}"]
    """, encoding="utf-8")
    report = run_doctor(config_file)
    assert report.is_healthy is True
