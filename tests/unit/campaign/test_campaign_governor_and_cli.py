"""Unit and end-to-end simulation tests for TASK-C5: Campaign Governor, Stopping Conditions & CLI."""

import json
from pathlib import Path
import subprocess
import pytest

from odoo_migrator.campaign.config import CampaignEnvironmentConfig, save_campaign_env
from odoo_migrator.campaign.governor import (
    CampaignGovernor,
    CampaignStatus,
    ModuleCampaignStatus,
)
from odoo_migrator.campaign.reporting import write_campaign_reports
from odoo_migrator.cli import main


def _create_project_and_env(tmp_path: Path) -> tuple[Path, CampaignEnvironmentConfig, Path]:
    customer = tmp_path / "customer_addons_16"
    mod = customer / "custom_partner"
    views = mod / "views"
    views.mkdir(parents=True)
    (mod / "__init__.py").write_text("\n", encoding="utf-8")
    (mod / "__manifest__.py").write_text(
        "{\n"
        "    'name': 'Custom Partner',\n"
        "    'version': '16.0.1.0.0',\n"
        "    'depends': ['base'],\n"
        "    'data': ['views/partner_views.xml'],\n"
        "    'installable': True,\n"
        "}\n",
        encoding="utf-8",
    )
    (views / "partner_views.xml").write_text(
        "<odoo>\n"
        "    <record id=\"view_custom_partner_tree\" model=\"ir.ui.view\">\n"
        "        <field name=\"name\">custom.partner.tree</field>\n"
        "        <field name=\"model\">res.partner</field>\n"
        "        <field name=\"arch\" type=\"xml\">\n"
        "            <tree string=\"Custom Partners\">\n"
        "                <field name=\"name\"/>\n"
        "            </tree>\n"
        "        </field>\n"
        "    </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )

    comm = tmp_path / "odoo19"
    (comm / "addons" / "base").mkdir(parents=True)
    ((comm / "addons" / "base") / "__manifest__.py").write_text("{'name': 'Base'}", encoding="utf-8")
    odoo_bin = comm / "odoo-bin"
    odoo_bin.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    py_bin = tmp_path / "python"
    py_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    env_cfg = CampaignEnvironmentConfig(
        community_path=str(comm),
        enterprise_path="",
        odoo_bin=str(odoo_bin),
        python_bin=str(py_bin),
    )
    env_file = tmp_path / "campaign_env.toml"
    save_campaign_env(env_cfg, env_file)
    return customer, env_cfg, env_file


def test_full_closed_loop_campaign_success_and_reports(tmp_path: Path) -> None:
    customer, env_cfg, _ = _create_project_and_env(tmp_path)
    campaigns_root = tmp_path / "campaigns"

    def fake_psql(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        sql = cmd[-1]
        if "FROM ir_module_module" in sql:
            return subprocess.CompletedProcess(cmd, 0, stdout="custom_partner|installed\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    def fake_odoo(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        log_path.write_text(
            "2026-11-14 21:00:00,000 100 INFO db odoo.modules.loading: Loading module custom_partner (1/1)\n"
            "2026-11-14 21:00:01,000 100 INFO db odoo.modules.loading: Modules loaded.\n",
            encoding="utf-8",
        )
        return 0, False

    gov = CampaignGovernor.init_campaign(
        customer_addons_path=customer,
        env_cfg=env_cfg,
        campaigns_root=campaigns_root,
        psql_runner=fake_psql,
        odoo_process_runner=fake_odoo,
    )
    scan_fix_summary = gov.run_scan_and_safe_fix()
    assert scan_fix_summary["fix_accounting"]["patches_applied"] >= 1

    iter_rec = gov.run_install_iteration()
    assert iter_rec.verified_installed_modules == ["custom_partner"]
    assert iter_rec.failed_modules == []

    state = gov.load_state()
    assert state.status is CampaignStatus.COMPLETED_SUCCESS
    assert state.module_statuses["custom_partner"] == ModuleCampaignStatus.VERIFIED_INSTALLED.value

    json_report, md_report = write_campaign_reports(state)
    assert json_report.is_file()
    assert md_report.is_file()
    report_data = json.loads(json_report.read_text(encoding="utf-8"))
    assert report_data["customer_source_untouched"] is True

    # Customer original XML still has `<tree>` while working copy has `<list>`
    assert "<tree" in (customer / "custom_partner/views/partner_views.xml").read_text(encoding="utf-8")
    assert "<list" in (state.config.working_addons_dir / "custom_partner/views/partner_views.xml").read_text(encoding="utf-8")


def test_governor_stops_on_no_progress_and_untracked_working_copy_edits(tmp_path: Path) -> None:
    customer, env_cfg, _ = _create_project_and_env(tmp_path)
    campaigns_root = tmp_path / "campaigns"

    def fake_psql_fail(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        sql = cmd[-1]
        if "FROM ir_module_module" in sql:
            return subprocess.CompletedProcess(cmd, 0, stdout="custom_partner|to install\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    def fake_odoo_fail(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        log_path.write_text(
            "2026-11-14 21:00:00,000 100 INFO db odoo.modules.loading: Loading module custom_partner (1/1)\n"
            "2026-11-14 21:00:01,000 100 ERROR db odoo.tools.convert: ParseError in custom_partner\n"
            "odoo.tools.convert.ParseError: Element '<xpath>' cannot be located in parent view\n",
            encoding="utf-8",
        )
        return 1, False

    gov = CampaignGovernor.init_campaign(
        customer_addons_path=customer,
        env_cfg=env_cfg,
        campaigns_root=campaigns_root,
        psql_runner=fake_psql_fail,
        odoo_process_runner=fake_odoo_fail,
    )
    gov.run_scan_and_safe_fix()

    # 1. Untracked direct edit in working_addons is blocked before install
    untracked_file = gov.load_state().config.working_addons_dir / "custom_partner" / "hack.py"
    untracked_file.write_text("# undocumented edit\n", encoding="utf-8")
    with pytest.raises(PermissionError, match="uncommitted modifications"):
        gov.run_install_iteration()
    untracked_file.unlink()

    # 2. First iteration detects STATIC_DETECTION_GAP and pauses for agent improvement
    iter1 = gov.run_install_iteration()
    assert iter1.failed_modules == ["custom_partner"]
    state = gov.load_state()
    assert state.status is CampaignStatus.AWAITING_AGENT_ACTION
    assert state.next_recommended_action["action"] == "improve_migrator_rule"

    # 3. Attempting another iteration without changing working_addons or rules hits STOPPED_NO_PROGRESS
    gov.run_install_iteration()
    state_after = gov.load_state()
    assert state_after.status is CampaignStatus.STOPPED_NO_PROGRESS


def test_cli_campaign_setup_init_and_status(tmp_path: Path, capsys) -> None:
    customer, env_cfg, env_file = _create_project_and_env(tmp_path)
    campaigns_root = tmp_path / "campaigns"

    # 1. CLI setup
    ret_setup = main(
        [
            "campaign",
            "setup",
            "--community-path",
            env_cfg.community_path,
            "--odoo-bin",
            env_cfg.odoo_bin,
            "--python-bin",
            env_cfg.python_bin,
            "--env-file",
            str(env_file),
        ]
    )
    assert ret_setup == 0
    capsys.readouterr()

    # 2. CLI init (with only the customer addons path)
    ret_init = main(
        [
            "campaign",
            "init",
            str(customer),
            "--campaigns-root",
            str(campaigns_root),
            "--env-file",
            str(env_file),
        ]
    )
    assert ret_init == 0
    init_out = json.loads(capsys.readouterr().out)
    assert init_out["status"] == "initialized"

    # 3. CLI status
    ret_status = main(
        [
            "campaign",
            "status",
            str(customer),
            "--campaigns-root",
            str(campaigns_root),
        ]
    )
    assert ret_status == 0
    status_out = json.loads(capsys.readouterr().out)
    assert status_out["module_statuses"]["custom_partner"] == "pending"
