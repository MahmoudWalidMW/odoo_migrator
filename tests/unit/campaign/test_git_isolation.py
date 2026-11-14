"""Unit and CLI tests for one-campaign-one-branch Git worktree isolation and merge-readiness audit."""

import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import pytest

from odoo_migrator.campaign.git_isolation import (
    audit_campaign_branch,
    derive_campaign_branch_name,
    evaluate_ready_for_merge,
    prepare_campaign_worktree,
)
from odoo_migrator.cli import main


def _init_fake_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@odoo-migrator.local"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.name", "Test Runner"], cwd=str(repo_dir), check=True)
    (repo_dir / ".gitignore").write_text(".odoo-migrator/\n.venv\n", encoding="utf-8")
    (repo_dir / "README.md").write_text("# Fake Repo\n", encoding="utf-8")
    subprocess.run(["git", "add", ".gitignore", "README.md"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit on main"], cwd=str(repo_dir), check=True, capture_output=True)


def test_prepare_worktree_preserves_dirty_primary_checkout(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    _init_fake_git_repo(repo_dir)

    # Create pre-existing staged, unstaged, and untracked files in primary repo
    (repo_dir / "staged.txt").write_text("staged user work\n", encoding="utf-8")
    subprocess.run(["git", "add", "staged.txt"], cwd=str(repo_dir), check=True)
    (repo_dir / "README.md").write_text("# Fake Repo with unstaged user edit\n", encoding="utf-8")
    (repo_dir / "untracked.txt").write_text("untracked user note\n", encoding="utf-8")

    wt_info = prepare_campaign_worktree(
        repo_root=repo_dir,
        from_version=16,
        to_version=19,
        campaign_id="abc19def",
        base_ref="main",
    )

    assert wt_info["branch_name"] == "campaign/16-to-19/abc19def"
    wt_dir = Path(wt_info["worktree_dir"])
    assert wt_dir.is_dir()

    # Verify primary repo still has its exact staged, unstaged, and untracked files untouched on `main`
    primary_branch = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=str(repo_dir),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert primary_branch == "main"
    assert (repo_dir / "staged.txt").read_text(encoding="utf-8") == "staged user work\n"
    assert (repo_dir / "README.md").read_text(encoding="utf-8") == "# Fake Repo with unstaged user edit\n"
    assert (repo_dir / "untracked.txt").read_text(encoding="utf-8") == "untracked user note\n"

    # Verify isolated worktree is clean and on `campaign/16-to-19/abc19def`
    audit = audit_campaign_branch(wt_dir, expected_branch="campaign/16-to-19/abc19def", base_ref="main")
    assert audit["passed"] is True
    assert audit["working_tree_clean"] is True
    assert audit["current_branch"] == "campaign/16-to-19/abc19def"


def test_audit_campaign_branch_detects_main_and_customer_or_personal_leaks(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    _init_fake_git_repo(repo_dir)

    # 1. Auditing `main` directly must fail
    main_audit = audit_campaign_branch(repo_dir, base_ref="main")
    assert main_audit["passed"] is False
    assert any("never modify 'main' directly" in v for v in main_audit["violations"])

    # 2. Prepare valid worktree and introduce a forbidden customer name & personal path in a commit
    wt_info = prepare_campaign_worktree(repo_dir, 16, 18, "cus18xyz", base_ref="main")
    wt_dir = Path(wt_info["worktree_dir"])

    bad_file = wt_dir / "src_leak.py"
    bad_file.write_text(
        "# leaked path /home/alice/secret_project and customer acme_secret_erp\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "src_leak.py"], cwd=str(wt_dir), check=True)
    subprocess.run(["git", "commit", "-m", "bad commit"], cwd=str(wt_dir), check=True, capture_output=True)

    leak_audit = audit_campaign_branch(
        wt_dir,
        expected_branch="campaign/16-to-18/cus18xyz",
        base_ref="main",
        customer_addons_path="/opt/customers/acme_secret_erp",
    )
    assert leak_audit["passed"] is False
    assert any("personal home directory path" in v for v in leak_audit["violations"])
    assert any("acme_secret_erp" in v for v in leak_audit["violations"])


def test_cli_prepare_worktree_and_audit_branch_ready_for_merge_gate(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo_dir = tmp_path / "repo"
    _init_fake_git_repo(repo_dir)

    # Setup fake Odoo 19 environment and sample addon
    v_dir = tmp_path / "odoo_versions" / "v19"
    comm = v_dir / "odoo19" / "addons" / "base"
    comm.mkdir(parents=True, exist_ok=True)
    (comm / "__manifest__.py").write_text('{"name": "Base 19", "version": "19.0.1.0"}', encoding="utf-8")
    (v_dir / "odoo19" / "odoo-bin").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    pybin = v_dir / "venv19" / "bin" / "python"
    pybin.parent.mkdir(parents=True, exist_ok=True)
    pybin.write_text("#!/bin/sh\n", encoding="utf-8")

    addons_dir = tmp_path / "customer_addons"
    mod = addons_dir / "sample_sale"
    mod.mkdir(parents=True, exist_ok=True)
    (mod / "__manifest__.py").write_text(
        '{"name": "Sample Sale", "version": "16.0.1.0.0", "depends": ["base"], "installable": True}\n',
        encoding="utf-8",
    )
    (mod / "__init__.py").write_text("", encoding="utf-8")
    versions_root = tmp_path / "odoo_versions"
    env_file = tmp_path / "campaign_env.toml"
    campaigns_root = tmp_path / "campaigns"

    assert main(["campaign", "setup", "--discover-root", str(versions_root), "--env-file", str(env_file)]) == 0
    capsys.readouterr()

    # 1. CLI `prepare-worktree`
    rc_wt = main(
        [
            "campaign",
            "prepare-worktree",
            "--addons-path",
            str(addons_dir),
            "--from",
            "16",
            "--to",
            "19",
            "--repo-root",
            str(repo_dir),
        ]
    )
    assert rc_wt == 0
    wt_out = json.loads(capsys.readouterr().out)
    cid = wt_out["campaign_id"]
    assert wt_out["branch_name"] == f"campaign/16-to-19/{cid}"
    wt_dir = Path(wt_out["worktree_dir"])

    # 2. Run campaign to COMPLETED_SUCCESS
    def fake_runner(cmd: list[str], timeout_sec: int, log_path: Path) -> tuple[int, bool]:
        log_path.write_text("2026-11-14 12:00:00,000 1 INFO db odoo.modules.loading: Modules loaded.\n", encoding="utf-8")
        return 0, False

    with (
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.create_disposable_db"),
        patch("odoo_migrator.campaign.db_manager.DisposableDbManager.drop_disposable_db", return_value=True),
        patch(
            "odoo_migrator.campaign.db_manager.DisposableDbManager.query_module_states",
            return_value={"sample_sale": "installed"},
        ),
        patch("odoo_migrator.campaign.odoo_harness._default_odoo_process_runner", side_effect=fake_runner),
    ):
        rc_run = main(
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
    assert rc_run == 0
    run_out = json.loads(capsys.readouterr().out)
    assert run_out["branch_name"] == f"campaign/16-to-19/{cid}"

    # 3. Without `--tests-passed`, `audit-branch` must return exit code 2 (`READY FOR MERGE: NO`)
    rc_audit_no_tests = main(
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
            str(wt_dir),
            "--campaigns-root",
            str(campaigns_root),
        ]
    )
    assert rc_audit_no_tests == 2
    audit_no_out = json.loads(capsys.readouterr().out)
    assert audit_no_out["merge_evaluation"]["ready_for_merge"] is False
    assert audit_no_out["merge_evaluation"]["ready_for_merge_label"] == "NO"

    # 4. With `--tests-passed` and clean campaign worktree, `audit-branch` returns exit code 0 (`READY FOR MERGE: YES`)
    rc_audit_ok = main(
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
            str(wt_dir),
            "--campaigns-root",
            str(campaigns_root),
            "--tests-passed",
        ]
    )
    assert rc_audit_ok == 0
    audit_ok_out = json.loads(capsys.readouterr().out)
    assert audit_ok_out["merge_evaluation"]["ready_for_merge"] is True
    assert audit_ok_out["merge_evaluation"]["ready_for_merge_label"] == "YES"
