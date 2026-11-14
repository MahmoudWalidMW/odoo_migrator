"""Git branch and worktree isolation for the one-campaign-one-branch policy.

Ensures every customer migration campaign executes on an isolated branch/worktree
(`campaign/<from>-to-<to>/<campaign-id>`) branched from `main`, without disturbing
pre-existing staged, unstaged, or untracked files in the developer's checkout,
and audits branch diffs before commit/PR to prevent customer data or artifact leaks.
"""

from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

from .governor import CampaignState, CampaignStatus, ModuleCampaignStatus
from .odoo_harness import ModuleTestValidationStatus
from .workspace import WorkspaceManager


CAMPAIGN_BRANCH_RE = re.compile(r"^campaign/[0-9]+-to-[0-9]+/[a-z0-9]{8}$")
FORBIDDEN_FILE_PATTERNS = (
    ".odoo-migrator/",
    ".sql",
    ".dump",
    ".conf",
    ".bak",
)
PERSONAL_PATH_RE = re.compile(r"(/home/[a-zA-Z0-9_.-]+|/Users/[a-zA-Z0-9_.-]+)")


def derive_campaign_branch_name(from_version: int, to_version: int, campaign_id: str) -> str:
    """Return the canonical branch name `campaign/<from>-to-<to>/<campaign-id>`."""
    branch = f"campaign/{int(from_version)}-to-{int(to_version)}/{campaign_id}"
    if not CAMPAIGN_BRANCH_RE.match(branch):
        raise ValueError(f"Invalid campaign branch name '{branch}' (expected campaign/<from>-to-<to>/<8char_id>)")
    return branch


def _run_git(cwd: Path, args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=check,
        capture_output=True,
        text=True,
    )


def prepare_campaign_worktree(
    repo_root: str | Path,
    from_version: int,
    to_version: int,
    campaign_id: str,
    base_ref: str = "main",
    worktrees_root: str | Path | None = None,
) -> dict[str, Any]:
    """Create or reuse an isolated Git worktree on `campaign/<from>-to-<to>/<campaign-id>`.

    Never runs `git checkout`, `git reset`, `git stash`, or `git clean` in `repo_root`,
    preserving all pre-existing staged, unstaged, and untracked files in the primary workspace.
    """
    root = Path(repo_root).resolve()
    if not (root / ".git").exists():
        raise ValueError(f"Not a Git repository root: {root}")

    branch_name = derive_campaign_branch_name(from_version, to_version, campaign_id)
    wt_base = Path(worktrees_root).resolve() if worktrees_root else (root / ".odoo-migrator" / "worktrees").resolve()
    wt_dir = (wt_base / campaign_id).resolve()

    if not wt_dir.exists():
        wt_dir.parent.mkdir(parents=True, exist_ok=True)
        branch_exists = (
            _run_git(root, [" show-ref", "--verify", "--quiet", f"refs/heads/{branch_name}"], check=False).returncode == 0
            if False
            else _run_git(root, ["show-ref", "--verify", "--quiet", f"refs/heads/{branch_name}"], check=False).returncode == 0
        )
        if branch_exists:
            _run_git(root, ["worktree", "add", str(wt_dir), branch_name])
        else:
            _run_git(root, ["worktree", "add", "-b", branch_name, str(wt_dir), base_ref])

    # Share `.venv` and `.odoo-migrator/campaign_env.toml` into the isolated worktree if present
    src_venv = root / ".venv"
    dst_venv = wt_dir / ".venv"
    if src_venv.exists() and not dst_venv.exists():
        dst_venv.symlink_to(src_venv, target_is_directory=True)

    src_env = root / ".odoo-migrator" / "campaign_env.toml"
    dst_env = wt_dir / ".odoo-migrator" / "campaign_env.toml"
    if src_env.is_file() and not dst_env.is_file():
        dst_env.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_env, dst_env)

    head_sha = _run_git(wt_dir, ["rev-parse", "HEAD"]).stdout.strip()
    return {
        "campaign_id": campaign_id,
        "branch_name": branch_name,
        "base_ref": base_ref,
        "repo_root": str(root),
        "worktree_dir": str(wt_dir),
        "head_commit": head_sha,
    }


def audit_campaign_branch(
    repo_or_worktree: str | Path,
    expected_branch: str | None = None,
    base_ref: str = "main",
    customer_addons_path: str | Path | None = None,
) -> dict[str, Any]:
    """Audit a campaign worktree/branch for branch policy, clean diff, and zero customer/personal leaks."""
    wt = Path(repo_or_worktree).resolve()
    violations: list[str] = []

    branch_proc = _run_git(wt, ["rev-parse", "--abbrev-ref", "HEAD"], check=False)
    current_branch = branch_proc.stdout.strip() if branch_proc.returncode == 0 else ""

    if current_branch in {"main", "master", "HEAD", ""}:
        violations.append(f"Forbidden branch '{current_branch}': campaigns must never modify 'main' directly.")
    elif not CAMPAIGN_BRANCH_RE.match(current_branch):
        violations.append(
            f"Branch '{current_branch}' does not match required pattern 'campaign/<from>-to-<to>/<campaign-id>'."
        )
    if expected_branch and current_branch != expected_branch:
        violations.append(f"Current branch '{current_branch}' does not match expected '{expected_branch}'.")

    head_proc = _run_git(wt, ["rev-parse", "HEAD"], check=False)
    head_commit = head_proc.stdout.strip() if head_proc.returncode == 0 else ""

    status_proc = _run_git(wt, ["status", "--porcelain"], check=False)
    dirty_lines = [line for line in status_proc.stdout.splitlines() if line.strip()]
    working_tree_clean = len(dirty_lines) == 0

    diff_names_proc = _run_git(wt, ["diff", "--name-only", base_ref], check=False)
    changed_files = sorted({line.strip() for line in diff_names_proc.stdout.splitlines() if line.strip()})
    for line in dirty_lines:
        path_part = line[3:].strip()
        if path_part and path_part not in changed_files:
            changed_files.append(path_part)
    changed_files.sort()

    for rel_path in changed_files:
        for pat in FORBIDDEN_FILE_PATTERNS:
            if rel_path.startswith(pat) or rel_path.endswith(pat):
                violations.append(f"Forbidden file or runtime artifact in branch changes: '{rel_path}'")

    diff_text_proc = _run_git(wt, ["diff", base_ref], check=False)
    added_lines = [
        line[1:]
        for line in diff_text_proc.stdout.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]
    added_blob = "\n".join(added_lines)

    if PERSONAL_PATH_RE.search(added_blob):
        violations.append("Diff contains hardcoded personal home directory path (/home/... or /Users/...).")

    if customer_addons_path:
        cust_p = Path(customer_addons_path).resolve()
        cust_slug = cust_p.name
        if str(cust_p) in added_blob or (len(cust_slug) >= 4 and cust_slug in added_blob):
            violations.append(f"Diff references customer project path or name ('{cust_slug}').")

    return {
        "passed": len(violations) == 0,
        "current_branch": current_branch,
        "head_commit": head_commit,
        "base_ref": base_ref,
        "working_tree_clean": working_tree_clean,
        "changed_files": changed_files,
        "violations": violations,
    }


def evaluate_ready_for_merge(
    state: CampaignState,
    branch_audit: dict[str, Any] | None = None,
    tests_passed: bool = False,
) -> dict[str, Any]:
    """Evaluate all mandatory READY FOR MERGE gates for a campaign."""
    blockers: list[str] = []
    branch_name = derive_campaign_branch_name(
        state.config.env.from_version,
        state.config.env.to_version,
        state.config.campaign_id,
    )

    if state.status is not CampaignStatus.COMPLETED_SUCCESS:
        blockers.append(f"Campaign status is '{state.status.value}' (expected 'completed_success').")

    non_installed = [
        f"{mod}={st}"
        for mod, st in sorted(state.module_statuses.items())
        if st not in {
            ModuleCampaignStatus.VERIFIED_INSTALLED.value,
            ModuleCampaignStatus.SKIPPED_NOT_INSTALLABLE.value,
        }
    ]
    if non_installed:
        blockers.append(f"Unverified installable modules remain: {', '.join(non_installed)}")

    # Verify Odoo module test validation from actual recorded test execution results
    installable_mods = [
        mod
        for mod, st in sorted(state.module_statuses.items())
        if st != ModuleCampaignStatus.SKIPPED_NOT_INSTALLABLE.value
    ]
    roster_mods = state.roster.get("modules", {})
    last_iter = state.iterations[-1] if state.iterations else None
    last_test_attempt = (
        last_iter.test_attempts[-1]
        if (last_iter and last_iter.test_attempts)
        else None
    )

    if installable_mods and last_test_attempt is None:
        blockers.append(
            "Stage 5 Odoo module test validation has not been executed or recorded on a second disposable database."
        )
    else:
        per_mod_res = (last_test_attempt or {}).get("per_module_results", {})
        for mod in installable_mods:
            tst = state.module_test_statuses.get(mod, ModuleTestValidationStatus.TESTS_NOT_RUN.value)
            has_tests = bool(roster_mods.get(mod, {}).get("has_tests", False))
            mod_exec = per_mod_res.get(mod, {})
            tests_run = int(mod_exec.get("tests_run", 0))
            failures = int(mod_exec.get("failures", 0))
            errors = int(mod_exec.get("errors", 0))

            if tst in {
                ModuleTestValidationStatus.MODULE_TESTS_FAILED.value,
                ModuleTestValidationStatus.TESTS_NOT_RUN.value,
                ModuleTestValidationStatus.INSTALLATION_PASSED.value,
            }:
                blockers.append(f"Module '{mod}' test validation status is '{tst}'.")
            elif has_tests and (tst != ModuleTestValidationStatus.MODULE_TESTS_PASSED.value or tests_run <= 0):
                blockers.append(
                    f"Module '{mod}' has discovered test files but recorded tests_run={tests_run} (status='{tst}')."
                )
            elif not has_tests and tests_run == 0 and tst != ModuleTestValidationStatus.NO_TESTS_FOUND.value:
                blockers.append(
                    f"Module '{mod}' has no discovered tests and 0 executed tests but was reported as '{tst}' "
                    f"instead of '{ModuleTestValidationStatus.NO_TESTS_FOUND.value}'."
                )
            if failures > 0 or errors > 0:
                blockers.append(f"Module '{mod}' has recorded test failures={failures}, errors={errors}.")

    ws = WorkspaceManager(state.config)
    if ws.verify_customer_integrity() != state.customer_snapshot_sha256:
        blockers.append("Customer source tree SHA-256 integrity check failed.")

    unverified_rules = [
        link.rule_id for link in state.traceability_links if not link.verified_on_fresh_copy
    ]
    if unverified_rules:
        blockers.append(f"Rules not verified on fresh working copy: {', '.join(unverified_rules)}")

    if branch_audit is not None:
        if not branch_audit.get("passed", False):
            blockers.extend(branch_audit.get("violations", ["Branch audit failed."]))
        if not branch_audit.get("working_tree_clean", False):
            blockers.append("Campaign worktree has uncommitted or untracked changes.")

    reg_recorded = bool(state.regression_suite_result.get("passed", False))
    if not (tests_passed or reg_recorded):
        blockers.append(
            "Required Migrator regression test suite has not been confirmed passed "
            "(run 'odoo-migrator campaign record-regression-suite' or pass '--tests-passed')."
        )

    return {
        "ready_for_merge": len(blockers) == 0,
        "ready_for_merge_label": "YES" if len(blockers) == 0 else "NO",
        "branch_name": branch_name,
        "blockers": blockers,
    }
