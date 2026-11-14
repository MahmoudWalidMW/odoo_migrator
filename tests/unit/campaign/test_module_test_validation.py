"""Unit and integration tests for Stage 5 Mandatory Odoo Module Test Validation."""

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from odoo_migrator.campaign.config import (
    CampaignConfig,
    CampaignEnvironmentConfig,
    save_campaign_env,
)
from odoo_migrator.campaign.git_isolation import (
    audit_campaign_branch,
    evaluate_ready_for_merge,
    prepare_campaign_worktree,
)
from odoo_migrator.campaign.governor import (
    CampaignGovernor,
    CampaignStatus,
    ModuleCampaignStatus,
)
from odoo_migrator.campaign.interventions import ManualInterventionLedger
from odoo_migrator.campaign.odoo_harness import (
    ModuleTestValidationStatus,
    build_odoo_install_command,
    build_odoo_test_command,
)
from odoo_migrator.campaign.workspace import WorkspaceManager
from odoo_migrator.cli import main
from odoo_migrator.domain.enums import (
    Confidence,
    FixPolicy,
    FixRisk,
    Impact,
    Scope,
)
from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.report import MigrationReport


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
    )


def _init_git_repo_On_main(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _run_git(repo_dir, "init", "-b", "main")
    _run_git(repo_dir, "config", "user.email", "ci@example.com")
    _run_git(repo_dir, "config", "user.name", "CI Bot")
    (repo_dir / ".gitignore").write_text(".odoo-migrator/\n", encoding="utf-8")
    (repo_dir / "src" / "odoo_migrator").mkdir(parents=True, exist_ok=True)
    (repo_dir / "src" / "odoo_migrator" / "__init__.py").write_text("", encoding="utf-8")
    (repo_dir / "tests").mkdir(parents=True, exist_ok=True)
    _run_git(repo_dir, "add", ".")
    _run_git(repo_dir, "commit", "-m", "initial commit")


def _create_fake_versions_root(base: Path) -> Path:
    root = base / "odoo_versions"
    for ver in (16, 17, 18, 19):
        v_dir = root / f"v{ver}"
        comm = v_dir / f"odoo{ver}" / "addons" / "base"
        comm.mkdir(parents=True, exist_ok=True)
        (comm / "__manifest__.py").write_text(
            f'{{"name": "Base {ver}", "version": "{ver}.0.1.0"}}',
            encoding="utf-8",
        )
        ent = v_dir / f"enterprise-{ver}.0" / "web_enterprise"
        ent.mkdir(parents=True, exist_ok=True)
        (ent / "__manifest__.py").write_text(
            f'{{"name": "Enterprise {ver}", "version": "{ver}.0.1.0"}}',
            encoding="utf-8",
        )
        obin = v_dir / f"odoo{ver}" / "odoo-bin"
        obin.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        pybin = v_dir / f"venv{ver}" / "bin" / "python"
        pybin.parent.mkdir(parents=True, exist_ok=True)
        pybin.write_text("#!/bin/sh\n", encoding="utf-8")
        conf_dir = v_dir / "conf"
        conf_dir.mkdir(parents=True, exist_ok=True)
        (conf_dir / f"v{ver}.conf").write_text(
            "[options]\ndb_host = localhost\ndb_port = 5432\ndb_user = admin\ndb_password = admin\n",
            encoding="utf-8",
        )
    return root


def _create_addon_with_tests(base: Path, *, include_tests: bool = True) -> Path:
    addons_dir = base / "customer_addons"
    mod = addons_dir / "alpha_crm"
    (mod / "models").mkdir(parents=True, exist_ok=True)
    (mod / "__manifest__.py").write_text(
        '{\n'
        '    "name": "Alpha CRM",\n'
        '    "version": "16.0.1.0.0",\n'
        '    "depends": ["base"],\n'
        '    "demo": ["demo/alpha_demo.xml"],\n'
        '    "installable": True,\n'
        '}\n',
        encoding="utf-8",
    )
    (mod / "__init__.py").write_text("from . import models\n", encoding="utf-8")
    (mod / "models" / "__init__.py").write_text("from . import lead\n", encoding="utf-8")
    (mod / "models" / "lead.py").write_text(
        "from odoo import fields, models\n\n\n"
        "class AlphaLead(models.Model):\n"
        "    _name = 'alpha.lead'\n"
        "    _description = 'Alpha Lead'\n\n"
        "    name = fields.Char(required=True)\n",
        encoding="utf-8",
    )
    if include_tests:
        (mod / "tests").mkdir(parents=True, exist_ok=True)
        (mod / "tests" / "__init__.py").write_text("from . import test_lead\n", encoding="utf-8")
        (mod / "tests" / "test_lead.py").write_text(
            "from odoo.tests import TransactionCase, tagged\n\n\n"
            "class TestAlphaLeadAtInstall(TransactionCase):\n"
            "    def test_create_lead_at_install(self):\n"
            "        lead = self.env['alpha.lead'].create({'name': 'Demo Lead'})\n"
            "        self.assertEqual(lead.name, 'Demo Lead')\n\n\n"
            "@tagged('post_install', '-at_install')\n"
            "class TestAlphaLeadPostInstall(TransactionCase):\n"
            "    def test_lead_flow_post_install(self):\n"
            "        lead = self.env['alpha.lead'].create({'name': 'Post Lead'})\n"
            "        self.assertTrue(bool(lead.id))\n",
            encoding="utf-8",
        )
    return addons_dir


def test_1_successful_installation_and_passing_at_and_post_install_tests(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """1. Successful installation on DB #1 + passing at_install and post_install tests on DB #2."""
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_addon_with_tests(tmp_path, include_tests=True)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root)
    env_file = tmp_path / "campaign_env.toml"
    save_campaign_env(env_cfg, env_file)
    campaigns_root = tmp_path / "campaigns"

    created_dbs: list[str] = []
    dropped_dbs: list[str] = []
    executed_cmds: list[list[str]] = []

    def fake_create_db(self, db_name: str) -> str:
        created_dbs.append(db_name)
        return db_name

    def fake_drop_db(self, db_name: str) -> bool:
        dropped_dbs.append(db_name)
        return True

    def fake_runner(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        executed_cmds.append(cmd)
        if "--test-enable" not in cmd:
            log_path.write_text(
                "2026-11-14 12:00:00,000 1 INFO db odoo.modules.loading: Modules loaded.\n",
                encoding="utf-8",
            )
        else:
            log_path.write_text(
                "2026-11-14 12:00:01,000 1 INFO db odoo.addons.alpha_crm.tests.test_lead: "
                "Starting TestAlphaLeadAtInstall.test_create_lead_at_install ...\n"
                "2026-11-14 12:00:02,000 1 INFO db odoo.service.server: Starting post tests\n"
                "2026-11-14 12:00:03,000 1 INFO db odoo.addons.alpha_crm.tests.test_lead: "
                "Starting TestAlphaLeadPostInstall.test_lead_flow_post_install ...\n"
                "2026-11-14 12:00:04,000 1 INFO db odoo.tests.stats: alpha_crm: 2 tests 0.15s 12 queries\n"
                "2026-11-14 12:00:04,100 1 INFO db odoo.tests.result: 0 failed, 0 error(s) of 2 tests\n",
                encoding="utf-8",
            )
        return 0, False

    with (
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.create_disposable_db", autospec=True, side_effect=fake_create_db),
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.drop_disposable_db", autospec=True, side_effect=fake_drop_db),
        patch(
            "odoo_migrator.campaign.db_manager.DisposableDbManager.query_module_states",
            return_value={"alpha_crm": "installed"},
        ),
        patch("odoo_migrator.campaign.odoo_harness._default_odoo_process_runner", side_effect=fake_runner),
    ):
        rc = main(
            [
                "campaign",
                "run",
                "--addons-path",
                str(addons_dir),
                "--from",
                "16",
                "--to",
                "19",
                "--env-file",
                str(env_file),
                "--campaigns-root",
                str(campaigns_root),
            ]
        )

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "completed_success"
    assert payload["verified_installed_modules"] == ["alpha_crm"]
    assert payload["module_test_statuses"] == {"alpha_crm": "MODULE_TESTS_PASSED"}
    assert payload["total_tests_run"] == 2
    assert payload["at_install_tests_run"] == 1
    assert payload["post_install_tests_run"] == 1
    assert payload["total_test_failures"] == 0
    assert payload["total_test_errors"] == 0

    # Two separate disposable databases created and dropped: *_all and *_test
    assert len(created_dbs) == 2
    assert created_dbs[0].endswith("_it01_all")
    assert created_dbs[1].endswith("_it01_test")
    assert dropped_dbs == created_dbs


def test_2_failing_at_install_and_post_install_tests_trigger_classification_loop(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """2. Failing at_install and post_install tests mark MODULE_TESTS_FAILED and trigger classification."""
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_addon_with_tests(tmp_path, include_tests=True)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root)
    env_file = tmp_path / "campaign_env.toml"
    save_campaign_env(env_cfg, env_file)
    campaigns_root = tmp_path / "campaigns"

    def fake_runner(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        if "--test-enable" not in cmd:
            log_path.write_text(
                "2026-11-14 12:00:00,000 1 INFO db odoo.modules.loading: Modules loaded.\n",
                encoding="utf-8",
            )
            return 0, False

        log_path.write_text(
            "2026-11-14 12:00:01,000 1 INFO db odoo.addons.alpha_crm.tests.test_lead: "
            "Starting TestAlphaLeadAtInstall.test_create_lead_at_install ...\n"
            "2026-11-14 12:00:01,500 1 ERROR db odoo.addons.alpha_crm.tests.test_lead: "
            "FAIL: TestAlphaLeadAtInstall.test_create_lead_at_install\n"
            "Traceback (most recent call last):\n"
            '  File "/tmp/working_addons/alpha_crm/tests/test_lead.py", line 6, in test_create_lead_at_install\n'
            "    self.assertEqual(lead.name, 'Expected')\n"
            "AssertionError: 'Demo Lead' != 'Expected'\n"
            "2026-11-14 12:00:02,000 1 INFO db odoo.service.server: Starting post tests\n"
            "2026-11-14 12:00:03,000 1 INFO db odoo.addons.alpha_crm.tests.test_lead: "
            "Starting TestAlphaLeadPostInstall.test_lead_flow_post_install ...\n"
            "2026-11-14 12:00:03,500 1 ERROR db odoo.addons.alpha_crm.tests.test_lead: "
            "ERROR: TestAlphaLeadPostInstall.test_lead_flow_post_install\n"
            "Traceback (most recent call last):\n"
            '  File "/tmp/working_addons/alpha_crm/tests/test_lead.py", line 12, in test_lead_flow_post_install\n'
            "    lead._deprecated_v16_api()\n"
            "AttributeError: 'alpha.lead' object has no attribute '_deprecated_v16_api'\n"
            "2026-11-14 12:00:04,000 1 INFO db odoo.tests.stats: alpha_crm: 2 tests 0.20s 10 queries\n"
            "2026-11-14 12:00:04,100 1 ERROR db odoo.tests.result: 1 failed, 1 error(s) of 2 tests\n",
            encoding="utf-8",
        )
        return 1, False

    with (
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.create_disposable_db"),
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.drop_disposable_db", return_value=True),
        patch(
            "odoo_migrator.campaign.db_manager.DisposableDbManager.query_module_states",
            return_value={"alpha_crm": "installed"},
        ),
        patch("odoo_migrator.campaign.odoo_harness._default_odoo_process_runner", side_effect=fake_runner),
    ):
        rc = main(
            [
                "campaign",
                "run",
                "--addons-path",
                str(addons_dir),
                "--from",
                "16",
                "--to",
                "19",
                "--env-file",
                str(env_file),
                "--campaigns-root",
                str(campaigns_root),
            ]
        )

    assert rc == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "awaiting_agent_action"
    assert payload["verified_installed_modules"] == ["alpha_crm"]
    assert payload["module_test_statuses"] == {"alpha_crm": "MODULE_TESTS_FAILED"}
    assert payload["failed_test_modules"] == ["alpha_crm"]
    assert payload["total_tests_run"] == 2
    assert payload["at_install_tests_run"] == 1
    assert payload["post_install_tests_run"] == 1
    assert payload["total_test_failures"] == 1
    assert payload["total_test_errors"] == 1
    assert payload["next_recommended_action"]["action"] == "improve_migrator_rule"


def test_3_no_tests_discovered_reported_as_no_tests_found(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """3. Module without tests/test_*.py and 0 executed tests is reported as NO_TESTS_FOUND."""
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_addon_with_tests(tmp_path, include_tests=False)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root)
    env_file = tmp_path / "campaign_env.toml"
    save_campaign_env(env_cfg, env_file)
    campaigns_root = tmp_path / "campaigns"

    def fake_runner(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        log_path.write_text(
            "2026-11-14 12:00:00,000 1 INFO db odoo.modules.loading: Modules loaded.\n"
            "2026-11-14 12:00:01,000 1 INFO db odoo.tests.result: 0 failed, 0 error(s) of 0 tests\n",
            encoding="utf-8",
        )
        return 0, False

    with (
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.create_disposable_db"),
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.drop_disposable_db", return_value=True),
        patch(
            "odoo_migrator.campaign.db_manager.DisposableDbManager.query_module_states",
            return_value={"alpha_crm": "installed"},
        ),
        patch("odoo_migrator.campaign.odoo_harness._default_odoo_process_runner", side_effect=fake_runner),
    ):
        rc = main(
            [
                "campaign",
                "run",
                "--addons-path",
                str(addons_dir),
                "--from",
                "16",
                "--to",
                "19",
                "--env-file",
                str(env_file),
                "--campaigns-root",
                str(campaigns_root),
            ]
        )

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "completed_success"
    assert payload["module_test_statuses"] == {"alpha_crm": ModuleTestValidationStatus.NO_TESTS_FOUND.value}
    assert payload["total_tests_run"] == 0


def test_4_test_runner_failure_or_zero_tests_run_when_has_tests_marks_tests_not_run(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """4. Module WITH test files (has_tests=True) that executes 0 tests is marked TESTS_NOT_RUN and never passed."""
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_addon_with_tests(tmp_path, include_tests=True)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root)
    env_file = tmp_path / "campaign_env.toml"
    save_campaign_env(env_cfg, env_file)
    campaigns_root = tmp_path / "campaigns"

    def fake_runner(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        # Even if exit_code is 0, 0 tests ran for a module that has `tests/test_lead.py`
        log_path.write_text(
            "2026-11-14 12:00:00,000 1 INFO db odoo.modules.loading: Modules loaded.\n"
            "2026-11-14 12:00:01,000 1 INFO db odoo.tests.result: 0 failed, 0 error(s) of 0 tests\n",
            encoding="utf-8",
        )
        return 0, False

    with (
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.create_disposable_db"),
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.drop_disposable_db", return_value=True),
        patch(
            "odoo_migrator.campaign.db_manager.DisposableDbManager.query_module_states",
            return_value={"alpha_crm": "installed"},
        ),
        patch("odoo_migrator.campaign.odoo_harness._default_odoo_process_runner", side_effect=fake_runner),
    ):
        rc = main(
            [
                "campaign",
                "run",
                "--addons-path",
                str(addons_dir),
                "--from",
                "16",
                "--to",
                "19",
                "--env-file",
                str(env_file),
                "--campaigns-root",
                str(campaigns_root),
            ]
        )

    assert rc == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] != "completed_success"
    assert payload["module_test_statuses"] == {"alpha_crm": ModuleTestValidationStatus.TESTS_NOT_RUN.value}
    assert payload["tests_not_run_modules"] == ["alpha_crm"]


def test_5_version_specific_executable_and_test_command_flags_17_18_19(tmp_path: Path) -> None:
    """5. Verify version-specific Odoo executable selection (17, 18, 19) and Odoo.sh test flags."""
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_addon_with_tests(tmp_path, include_tests=True)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root)

    for target_ver in (17, 18, 19):
        bound_env = env_cfg.for_transition(16, target_ver)
        cfg = CampaignConfig(
            campaign_id=f"testv{target_ver:02d}a",
            customer_addons_path=str(addons_dir),
            campaign_dir=str(tmp_path / f"camp_{target_ver}"),
            env=bound_env,
        )
        install_cmd = build_odoo_install_command(
            config=cfg,
            db_name=f"odoorun_camp_testv{target_ver:02d}a_it01_all",
            modules=["alpha_crm"],
            log_path=tmp_path / f"install_{target_ver}.log",
            filestore_dir=tmp_path / f"fs_install_{target_ver}",
        )
        test_cmd = build_odoo_test_command(
            config=cfg,
            db_name=f"odoorun_camp_testv{target_ver:02d}a_it01_test",
            modules=["alpha_crm"],
            log_path=tmp_path / f"test_{target_ver}.log",
            filestore_dir=tmp_path / f"fs_test_{target_ver}",
        )

        # Executable selection matches target version
        assert install_cmd[0].endswith(f"v{target_ver}/venv{target_ver}/bin/python")
        assert install_cmd[1].endswith(f"v{target_ver}/odoo{target_ver}/odoo-bin")
        assert test_cmd[0].endswith(f"v{target_ver}/venv{target_ver}/bin/python")
        assert test_cmd[1].endswith(f"v{target_ver}/odoo{target_ver}/odoo-bin")

        # Install command uses --without-demo=all and --no-http
        assert "--without-demo=all" in install_cmd
        assert "--no-http" in install_cmd
        assert "--test-enable" not in install_cmd

        # Test command enables test runner + demo data (never passes --without-demo=all or --no-http)
        assert "--test-enable" in test_cmd
        assert "--test-tags=/alpha_crm" in test_cmd
        assert "--stop-after-init" in test_cmd
        assert "--without-demo=all" not in test_cmd
        assert "--no-http" not in test_cmd


def test_6_prevent_false_ready_for_merge_and_protect_customer_tests(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """6. Prevent false READY FOR MERGE and block skipping/deleting/weakening customer tests."""
    repo_dir = tmp_path / "repo"
    _init_git_repo_On_main(repo_dir)
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_addon_with_tests(tmp_path, include_tests=True)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root).for_transition(16, 19)

    campaigns_root = tmp_path / "campaigns"
    gov = CampaignGovernor.init_campaign(
        customer_addons_path=addons_dir,
        env_cfg=env_cfg,
        campaigns_root=campaigns_root,
        campaign_id="mergetst",
    )
    wt_info = prepare_campaign_worktree(
        repo_root=repo_dir,
        from_version=16,
        to_version=19,
        campaign_id="mergetst",
        base_ref="main",
    )
    wt_dir = Path(wt_info["worktree_dir"])
    branch_audit = audit_campaign_branch(
        repo_or_worktree=wt_dir,
        expected_branch=wt_info["branch_name"],
        base_ref="main",
        customer_addons_path=addons_dir,
    )
    assert branch_audit["passed"] is True

    # Case A: Even if status is manually forced to COMPLETED_SUCCESS and tests_passed=True is passed,
    # missing Stage 5 `test_attempts` MUST block READY FOR MERGE!
    state = gov.load_state()
    state.status = CampaignStatus.COMPLETED_SUCCESS
    state.module_statuses = {"alpha_crm": ModuleCampaignStatus.VERIFIED_INSTALLED.value}
    gov.save_state(state)

    eval_no_test_attempt = evaluate_ready_for_merge(state, branch_audit=branch_audit, tests_passed=True)
    assert eval_no_test_attempt["ready_for_merge"] is False
    assert any("Stage 5 Odoo module test validation" in b for b in eval_no_test_attempt["blockers"])

    # Case B: ManualInterventionLedger MUST reject skipping, deleting, or weakening customer tests
    ws = WorkspaceManager(state.config)
    ledger = ManualInterventionLedger(ws)
    fake_finding = Finding(
        id="F-TEST-001",
        rule_id="PY19-TEST-DUMMY-001",
        file_path="alpha_crm/tests/test_lead.py",
        start_line=1,
        end_line=1,
        fingerprint="FP-TEST-001",
        impact=Impact.RUNTIME,
        confidence=Confidence.CONFIRMED,
        scope=Scope.TEST,
        title="Dummy manual finding in test file",
        message="Dummy finding",
        suggestion="Adjust manually",
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.SEMANTIC,
    )
    fake_report = MigrationReport(findings=[fake_finding])

    # Attempt 1: Add self.skipTest(...)
    with pytest.raises(PermissionError, match="never skip or disable customer tests"):
        ledger.apply_and_record(
            report=fake_report,
            finding_fingerprint="FP-TEST-001",
            rationale="Try to skip failing test",
            target_snippet="lead = self.env['alpha.lead'].create({'name': 'Demo Lead'})",
            replacement_snippet="self.skipTest('skipping broken test')",
        )

    # Attempt 2: Delete a `def test_*` method
    with pytest.raises(PermissionError, match="never delete or rename customer test method"):
        ledger.apply_and_record(
            report=fake_report,
            finding_fingerprint="FP-TEST-001",
            rationale="Try to delete test method",
            target_snippet="    def test_lead_flow_post_install(self):\n        lead = self.env['alpha.lead'].create({'name': 'Post Lead'})\n        self.assertTrue(bool(lead.id))\n",
            replacement_snippet="    def helper_not_a_test(self):\n        pass\n",
        )

    # Attempt 3: Remove assertions from a customer test
    with pytest.raises(PermissionError, match="never remove or weaken assertions in customer tests"):
        ledger.apply_and_record(
            report=fake_report,
            finding_fingerprint="FP-TEST-001",
            rationale="Try to remove assertion",
            target_snippet="        self.assertEqual(lead.name, 'Demo Lead')\n",
            replacement_snippet="        pass\n",
        )


def test_7_resume_campaign_after_module_test_failure_to_ready_for_merge(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """7. Resume campaign after Stage 5 module-test failure -> fix -> rerun install + tests -> READY FOR MERGE."""
    repo_dir = tmp_path / "repo"
    _init_git_repo_On_main(repo_dir)
    versions_root = _create_fake_versions_root(tmp_path)
    addons_dir = _create_addon_with_tests(tmp_path, include_tests=True)
    env_cfg = CampaignEnvironmentConfig.discover_from_versions_root(versions_root)
    env_file = tmp_path / "campaign_env.toml"
    save_campaign_env(env_cfg, env_file)
    campaigns_root = tmp_path / "campaigns"

    call_counter = {"test_runs": 0}

    def fake_runner(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        if "--test-enable" not in cmd:
            log_path.write_text(
                "2026-11-14 12:00:00,000 1 INFO db odoo.modules.loading: Modules loaded.\n",
                encoding="utf-8",
            )
            return 0, False

        call_counter["test_runs"] += 1
        if call_counter["test_runs"] == 1:
            # Iteration 1: Stage 5 post_install test fails
            log_path.write_text(
                "2026-11-14 12:00:01,000 1 INFO db odoo.addons.alpha_crm.tests.test_lead: "
                "Starting TestAlphaLeadAtInstall.test_create_lead_at_install ...\n"
                "2026-11-14 12:00:02,000 1 INFO db odoo.service.server: Starting post tests\n"
                "2026-11-14 12:00:03,000 1 INFO db odoo.addons.alpha_crm.tests.test_lead: "
                "Starting TestAlphaLeadPostInstall.test_lead_flow_post_install ...\n"
                "2026-11-14 12:00:03,500 1 ERROR db odoo.addons.alpha_crm.tests.test_lead: "
                "FAIL: TestAlphaLeadPostInstall.test_lead_flow_post_install\n"
                "Traceback (most recent call last):\n"
                '  File "/tmp/working_addons/alpha_crm/tests/test_lead.py", line 12, in test_lead_flow_post_install\n'
                "    self.assertTrue(bool(lead.id))\n"
                "AssertionError: False is not true\n"
                "2026-11-14 12:00:04,000 1 INFO db odoo.tests.stats: alpha_crm: 2 tests 0.12s 8 queries\n"
                "2026-11-14 12:00:04,100 1 ERROR db odoo.tests.result: 1 failed, 0 error(s) of 2 tests\n",
                encoding="utf-8",
            )
            return 1, False

        # Iteration 2: Both at_install and post_install tests pass
        log_path.write_text(
            "2026-11-14 12:00:01,000 1 INFO db odoo.addons.alpha_crm.tests.test_lead: "
            "Starting TestAlphaLeadAtInstall.test_create_lead_at_install ...\n"
            "2026-11-14 12:00:02,000 1 INFO db odoo.service.server: Starting post tests\n"
            "2026-11-14 12:00:03,000 1 INFO db odoo.addons.alpha_crm.tests.test_lead: "
            "Starting TestAlphaLeadPostInstall.test_lead_flow_post_install ...\n"
            "2026-11-14 12:00:04,000 1 INFO db odoo.tests.stats: alpha_crm: 2 tests 0.12s 8 queries\n"
            "2026-11-14 12:00:04,100 1 INFO db odoo.tests.result: 0 failed, 0 error(s) of 2 tests\n",
            encoding="utf-8",
        )
        return 0, False

    with (
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.create_disposable_db"),
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.drop_disposable_db", return_value=True),
        patch(
            "odoo_migrator.campaign.db_manager.DisposableDbManager.query_module_states",
            return_value={"alpha_crm": "installed"},
        ),
        patch("odoo_migrator.campaign.odoo_harness._default_odoo_process_runner", side_effect=fake_runner),
    ):
        # Iteration 1 stops at awaiting_agent_action due to Stage 5 test failure
        rc1 = main(
            [
                "campaign",
                "run",
                "--addons-path",
                str(addons_dir),
                "--from",
                "16",
                "--to",
                "19",
                "--env-file",
                str(env_file),
                "--campaigns-root",
                str(campaigns_root),
            ]
        )
        assert rc1 == 1
        out1 = json.loads(capsys.readouterr().out)
        assert out1["status"] == "awaiting_agent_action"
        assert out1["iteration"] == 1
        assert out1["module_test_statuses"] == {"alpha_crm": "MODULE_TESTS_FAILED"}

        # Simulate agent verifying a new Migrator rule (updates rule_set_fingerprint / resets status to ready_for_install)
        gov = CampaignGovernor(Path(out1["campaign_dir"]))
        st = gov.load_state()
        st.status = CampaignStatus.READY_FOR_INSTALL
        st.iterations[-1].rule_set_fingerprint = "prior_rule_fingerprint"
        gov.save_state(st)

        # Resume campaign run -> Iteration 2 re-runs install + module tests and succeeds!
        rc2 = main(
            [
                "campaign",
                "run",
                "--addons-path",
                str(addons_dir),
                "--from",
                "16",
                "--to",
                "19",
                "--env-file",
                str(env_file),
                "--campaigns-root",
                str(campaigns_root),
            ]
        )
        assert rc2 == 0
        out2 = json.loads(capsys.readouterr().out)
        assert out2["status"] == "completed_success"
        assert out2["iteration"] == 2
        assert out2["module_test_statuses"] == {"alpha_crm": "MODULE_TESTS_PASSED"}
        assert out2["total_tests_run"] == 2

    # Record regression suite result and verify `audit-branch` reports READY FOR MERGE: YES
    wt_info = prepare_campaign_worktree(
        repo_root=repo_dir,
        from_version=16,
        to_version=19,
        campaign_id=out2["campaign_id"],
        base_ref="main",
    )
    rc_reg = main(
        [
            "campaign",
            "record-regression-suite",
            "--addons-path",
            str(addons_dir),
            "--from",
            "16",
            "--to",
            "19",
            "--passed",
            "--exit-code",
            "0",
            "--command",
            "pytest -q",
            "--campaigns-root",
            str(campaigns_root),
        ]
    )
    assert rc_reg == 0
    capsys.readouterr()

    rc_audit = main(
        [
            "campaign",
            "audit-branch",
            "--addons-path",
            str(addons_dir),
            "--from",
            "16",
            "--to",
            "19",
            "--worktree",
            wt_info["worktree_dir"],
            "--base-ref",
            "main",
            "--campaigns-root",
            str(campaigns_root),
        ]
    )
    assert rc_audit == 0
    audit_payload = json.loads(capsys.readouterr().out)
    assert audit_payload["merge_evaluation"]["ready_for_merge"] is True
    assert audit_payload["merge_evaluation"]["ready_for_merge_label"] == "YES"
