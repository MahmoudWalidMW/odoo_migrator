"""Unit tests for Phase 7 benchmark corpus and golden report validation."""

import json
from pathlib import Path
import time
import pytest

from odoo_migrator.analysis import run_migration_scan
from odoo_migrator.config import Config, MigrationConfig, ProjectConfig
from odoo_migrator.reporting.json_report import serialize_report_to_json
from tests.unit.test_regression_corpus import _build_test_target_index


BENCHMARKS_DIR = Path("tests/fixtures/benchmarks")
GOLDEN_DIR = Path("tests/golden")


def test_clean_odoo19_benchmark() -> None:
    """Scan clean_odoo19_addon: 0 confirmed blockers, 0 safe fixes, matches golden report."""
    target_idx = _build_test_target_index()
    cfg = Config(
        project=ProjectConfig(addons_paths=[str(BENCHMARKS_DIR / "clean_odoo19_addon")]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )

    start = time.perf_counter()
    report, _ = run_migration_scan(cfg, target_index=target_idx)
    elapsed = time.perf_counter() - start

    assert report.summary["confirmed_blockers"] == 0
    assert report.summary["safe_fixes_available"] == 0
    assert len(report.findings) == 0
    assert elapsed < 5.0

    golden_file = GOLDEN_DIR / "clean_odoo19_report.json"
    assert golden_file.exists(), f"Golden file missing: {golden_file}"
    golden_data = json.loads(golden_file.read_text(encoding="utf-8"))
    actual_data = json.loads(serialize_report_to_json(report))
    golden_data["tool_version"] = actual_data["tool_version"]

    assert actual_data == golden_data


def test_migrated_live_benchmark() -> None:
    """Scan migrated_live_addon: 0 confirmed blockers, matches golden report, byte-for-byte deterministic."""
    target_idx = _build_test_target_index()
    cfg = Config(
        project=ProjectConfig(addons_paths=[str(BENCHMARKS_DIR / "migrated_live_addon")]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )

    # Run 1
    start = time.perf_counter()
    report1, _ = run_migration_scan(cfg, target_index=target_idx)
    elapsed = time.perf_counter() - start

    assert report1.summary["confirmed_blockers"] == 0
    assert len(report1.findings) == 0
    assert elapsed < 5.0

    serialized1 = serialize_report_to_json(report1)

    # Run 2 (Determinism)
    report2, _ = run_migration_scan(cfg, target_index=target_idx)
    serialized2 = serialize_report_to_json(report2)

    assert serialized1 == serialized2, "Report output is not byte-for-byte deterministic across runs"

    # Golden comparison
    golden_file = GOLDEN_DIR / "migrated_live_report.json"
    assert golden_file.exists(), f"Golden file missing: {golden_file}"
    golden_data = json.loads(golden_file.read_text(encoding="utf-8"))
    actual_data = json.loads(serialized1)
    golden_data["tool_version"] = actual_data["tool_version"]

    assert actual_data == golden_data
