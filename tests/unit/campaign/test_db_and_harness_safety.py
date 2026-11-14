"""Unit tests for TASK-C2: Disposable Database Guard & Fresh-Install Odoo Harness."""

from pathlib import Path
import subprocess
import pytest

from odoo_migrator.campaign.config import CampaignConfig, CampaignEnvironmentConfig
from odoo_migrator.campaign.db_manager import (
    DisposableDbManager,
    assert_disposable_db_name,
    format_disposable_db_name,
)
from odoo_migrator.campaign.odoo_harness import (
    OdooRuntimeHarness,
    build_odoo_install_command,
)


def _make_fake_psql_runner(existing_dbs: set[str], module_states: dict[str, str]):
    calls: list[list[str]] = []

    def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        calls.append(cmd)
        sql = cmd[-1]
        if "FROM pg_roles" in sql:
            return subprocess.CompletedProcess(cmd, 0, stdout="admin|t|t\n", stderr="")
        if "FROM pg_database" in sql:
            for db in existing_dbs:
                if f"'{db}'" in sql:
                    return subprocess.CompletedProcess(cmd, 0, stdout="1\n", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if sql.startswith("CREATE DATABASE"):
            db = sql.split('"')[1]
            existing_dbs.add(db)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "FROM ir_module_module" in sql:
            lines = [f"{k}|{v}" for k, v in sorted(module_states.items())]
            return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(lines) + "\n", stderr="")
        if sql.startswith("DROP DATABASE"):
            db = sql.split('"')[1]
            existing_dbs.discard(db)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    return _run, calls


def test_disposable_db_name_guard_rejects_customer_and_system_dbs(tmp_path: Path) -> None:
    for forbidden in (
        "postgres",
        "template0",
        "template1",
        "odoo19",
        "nemowamal_16",
        "alhadeer_prod",
        "odoorun_camp_short_it01",
        "odoorun_camp_12345678_it1",
        "odoorun_camp_12345678_it01; DROP DATABASE postgres;",
    ):
        with pytest.raises(PermissionError, match="Refusing database operation"):
            assert_disposable_db_name(forbidden)

    valid = format_disposable_db_name("camp-1234-abcd", 1, suffix="wave_0")
    assert valid == "odoorun_camp_camp1234_it01_wave_0"
    assert_disposable_db_name(valid)


def test_db_manager_refuses_unrecorded_drop_and_tracks_owned_dbs(tmp_path: Path) -> None:
    existing_dbs: set[str] = {"customer_live_db"}
    runner, _ = _make_fake_psql_runner(existing_dbs, {"mod_a": "installed"})
    env = CampaignEnvironmentConfig()
    mgr = DisposableDbManager(tmp_path, env, runner=runner)

    ok, msg = mgr.check_postgres_ready()
    assert ok is True
    assert "privileges" in msg

    # Refuses dropping existing customer DB
    with pytest.raises(PermissionError):
        mgr.drop_disposable_db("customer_live_db")

    # Refuses dropping valid-looking disposable DB that was NOT created by this campaign
    unowned = "odoorun_camp_deadbeef_it01_all"
    with pytest.raises(PermissionError, match="not found in campaign creation ledger"):
        mgr.drop_disposable_db(unowned)

    # Creates, queries, and drops owned disposable DB
    owned = format_disposable_db_name("deadbeef", 1, suffix="all")
    mgr.create_disposable_db(owned)
    assert owned in existing_dbs
    assert mgr.is_owned_by_campaign(owned)

    states = mgr.query_module_states(owned, ["mod_a"])
    assert states == {"mod_a": "installed"}

    assert mgr.drop_disposable_db(owned) is True
    assert owned not in existing_dbs
    assert "customer_live_db" in existing_dbs


def test_odoo_runtime_harness_requires_both_zero_exit_and_installed_state(tmp_path: Path) -> None:
    existing_dbs: set[str] = set()
    module_states = {"mod_a": "installed", "mod_b": "to install"}
    psql_runner, _ = _make_fake_psql_runner(existing_dbs, module_states)

    comm = tmp_path / "odoo19"
    (comm / "addons").mkdir(parents=True)
    odoo_bin = comm / "odoo-bin"
    odoo_bin.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    py_bin = tmp_path / "python"
    py_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    env = CampaignEnvironmentConfig(
        community_path=str(comm),
        odoo_bin=str(odoo_bin),
        python_bin=str(py_bin),
    )
    cfg = CampaignConfig(
        campaign_id="abcd1234",
        customer_addons_path=str(tmp_path / "cust"),
        campaign_dir=str(tmp_path / "camp"),
        env=env,
    )
    cfg.working_addons_dir.mkdir(parents=True)

    # Verify build_odoo_install_command rejects non-disposable DB
    with pytest.raises(PermissionError):
        build_odoo_install_command(cfg, "customer_db", ["mod_a"], tmp_path / "a.log", tmp_path / "fs")

    def fake_odoo_proc(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        assert "--stop-after-init" in cmd
        assert "--no-http" in cmd
        assert "--without-demo=all" in cmd
        log_path.write_text("2026-11-14 INFO db odoo.modules.loading: Modules loaded.\n", encoding="utf-8")
        return 0, False

    db_mgr = DisposableDbManager(cfg.campaign_dir, env, runner=psql_runner)
    harness = OdooRuntimeHarness(cfg, db_mgr, process_runner=fake_odoo_proc)
    res = harness.run_install_attempt(1, ["mod_a", "mod_b"], tmp_path / "logs")

    # Even though odoo-bin exited 0, mod_b is 'to install' in ir_module_module -> must NOT be verified_installed
    assert res.verified_installed == ["mod_a"]
    assert res.failed_modules == ["mod_b"]
    assert res.db_dropped is True
    assert len(existing_dbs) == 0
