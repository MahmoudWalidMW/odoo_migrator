"""Unit tests for TASK-C1: Isolated Workspace, Config & Topological Module Roster."""

from pathlib import Path
import pytest

from odoo_migrator.campaign.config import (
    CampaignConfig,
    CampaignEnvironmentConfig,
    load_campaign_env,
    save_campaign_env,
)
from odoo_migrator.campaign.roster import build_module_roster
from odoo_migrator.campaign.workspace import (
    FatalSourceIntegrityError,
    WorkspaceManager,
)
from odoo_migrator.reporting.json_report import is_protected_reference_tree


def _create_sample_customer_project(root: Path) -> Path:
    customer = root / "customer_addons_16"
    customer.mkdir(parents=True)

    mod_a = customer / "mod_a"
    mod_a.mkdir()
    (mod_a / "__init__.py").write_text("from . import models\n", encoding="utf-8")
    (mod_a / "__manifest__.py").write_text(
        "{'name': 'Mod A', 'version': '16.0.1.0.0', 'depends': ['base'], 'installable': True}\n",
        encoding="utf-8",
    )

    mod_b = customer / "mod_b"
    mod_b.mkdir()
    (mod_b / "__init__.py").write_text("\n", encoding="utf-8")
    (mod_b / "__manifest__.py").write_text(
        "{'name': 'Mod B', 'version': '16.0.1.0.0', 'depends': ['mod_a'], 'installable': True}\n",
        encoding="utf-8",
    )

    mod_disabled = customer / "mod_disabled"
    mod_disabled.mkdir()
    (mod_disabled / "__manifest__.py").write_text(
        "{'name': 'Disabled', 'version': '16.0.1.0.0', 'depends': ['base'], 'installable': False}\n",
        encoding="utf-8",
    )
    return customer


def test_campaign_env_save_load_and_from_odoo_conf(tmp_path: Path) -> None:
    comm = tmp_path / "odoo19"
    (comm / "addons" / "base").mkdir(parents=True)
    ((comm / "addons" / "base") / "__manifest__.py").write_text("{'name': 'Base'}", encoding="utf-8")
    odoo_bin = comm / "odoo-bin"
    odoo_bin.write_text("#!/usr/bin/env python3\n", encoding="utf-8")

    ent = tmp_path / "enterprise-19.0"
    ent.mkdir()

    venv_py = tmp_path / "venv19" / "bin" / "python"
    venv_py.parent.mkdir(parents=True)
    venv_py.write_text("#!/bin/sh\n", encoding="utf-8")

    odoo_conf = tmp_path / "test.conf"
    odoo_conf.write_text(
        f"[options]\ndb_user = myuser\ndb_password = mypass\ndb_host = 127.0.0.1\ndb_port = 5433\n"
        f"addons_path = {comm / 'addons'},{ent}\n",
        encoding="utf-8",
    )

    env_cfg = CampaignEnvironmentConfig.from_odoo_conf(odoo_conf)
    assert env_cfg.community_path == str(comm.resolve())
    assert env_cfg.enterprise_path == str(ent.resolve())
    assert env_cfg.odoo_bin == str(odoo_bin.resolve())
    assert env_cfg.python_bin == str(venv_py.resolve())
    assert env_cfg.db_user == "myuser"
    assert env_cfg.db_port == 5433
    assert env_cfg.validate() == []

    env_file = tmp_path / "campaign_env.toml"
    save_campaign_env(env_cfg, env_file)
    loaded = load_campaign_env(env_file)
    assert loaded == env_cfg


def test_workspace_isolation_and_customer_immutability_guard(tmp_path: Path) -> None:
    customer = _create_sample_customer_project(tmp_path)
    campaign_dir = tmp_path / "campaigns" / "camp_01"
    env_cfg = CampaignEnvironmentConfig(
        community_path="",
        enterprise_path="",
        odoo_bin="",
        python_bin="",
    )
    cfg = CampaignConfig(
        campaign_id="camp0001",
        customer_addons_path=str(customer),
        campaign_dir=str(campaign_dir),
        env=env_cfg,
    )
    ws = WorkspaceManager(cfg)
    cust_digest, work_digest = ws.initialize()
    assert cust_digest == work_digest
    assert is_protected_reference_tree(customer)
    assert not is_protected_reference_tree(ws.working_dir)

    # Mutate working copy and verify customer remains untouched
    target_manifest = ws.working_dir / "mod_a" / "__manifest__.py"
    target_manifest.write_text(
        "{'name': 'Mod A', 'version': '19.0.1.0.0', 'depends': ['base'], 'installable': True}\n",
        encoding="utf-8",
    )
    assert not ws.is_working_git_clean()
    assert ws.commit_working_copy("Upgrade mod_a version") is True
    assert ws.is_working_git_clean()
    assert ws.verify_customer_integrity() == cust_digest
    assert ws.compute_working_tree_digest() != cust_digest

    # Reset working copy from immutable baseline
    reset_digest = ws.reset_working_copy_from_baseline()
    assert reset_digest == cust_digest

    # Simulate unauthorized external tamper on customer folder -> must raise FatalSourceIntegrityError
    (customer / "mod_a" / "tamper.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(FatalSourceIntegrityError, match="Original customer project"):
        ws.verify_customer_integrity()


def test_roster_topological_waves_missing_deps_and_cycles(tmp_path: Path) -> None:
    customer = _create_sample_customer_project(tmp_path)
    comm = tmp_path / "odoo19"
    (comm / "addons" / "sale").mkdir(parents=True)
    ((comm / "addons" / "sale") / "__manifest__.py").write_text("{'name': 'Sale'}", encoding="utf-8")

    # Add module with missing dependency
    mod_missing = customer / "mod_missing"
    mod_missing.mkdir()
    (mod_missing / "__manifest__.py").write_text(
        "{'name': 'Missing', 'version': '16.0.1.0.0', 'depends': ['nonexistent_addon']}\n",
        encoding="utf-8",
    )

    # Add cycle between cyc_1 and cyc_2
    for name, dep in (("cyc_1", "cyc_2"), ("cyc_2", "cyc_1")):
        d = customer / name
        d.mkdir()
        (d / "__manifest__.py").write_text(
            f"{{'name': '{name}', 'version': '16.0.1.0.0', 'depends': ['{dep}']}}\n",
            encoding="utf-8",
        )

    roster = build_module_roster(customer, community_path=comm)
    assert roster.installable_waves == [["mod_a"], ["mod_b"]]
    assert roster.skipped_not_installable == ["mod_disabled"]
    assert "mod_missing" in roster.blocked_missing_deps
    assert roster.blocked_missing_deps["mod_missing"] == ["nonexistent_addon"]
    assert roster.dependency_cycles == [["cyc_1", "cyc_2"]]
