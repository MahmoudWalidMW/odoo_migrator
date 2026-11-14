"""Git working tree safety checks for automated fixers."""

from pathlib import Path
import subprocess

from odoo_migrator.reporting.json_report import is_protected_reference_tree


READONLY_REFERENCE_PATHS: tuple[str, ...] = (
    "odoo19",
    "enterprise-19.0",
    "odoo_versions",
)


def _is_readonly_reference_tree(path: Path | str) -> bool:
    """Ensure no Git command is ever invoked against extracted reference source trees."""
    if is_protected_reference_tree(path):
        return True
    resolved_parts = Path(path).resolve().parts
    return any(ref in resolved_parts for ref in READONLY_REFERENCE_PATHS)


def find_git_root(path: Path | str) -> Path | None:
    """Find the Git repository root enclosing the specified path, if any."""
    if _is_readonly_reference_tree(path):
        return None

    current = Path(path).resolve()
    if current.is_file():
        current = current.parent

    while current != current.parent:
        if (current / ".git").exists():
            return current
        current = current.parent

    return None


def check_git_clean(target_path: Path | str, allow_dirty: bool = False) -> tuple[bool, str]:
    """
    Check that the target working tree is clean before safe fixes are applied.
    Returns: (is_safe_to_proceed, reason)
    """
    if allow_dirty:
        return True, "Dirty working tree explicitly permitted via --allow-dirty."

    if _is_readonly_reference_tree(target_path):
        return False, "Target path is inside read-only reference source tree; mutation is strictly forbidden."

    git_root = find_git_root(target_path)
    if git_root is None:
        return False, (
            "Target is not within a Git repository. A clean Git worktree is required "
            "for automated fixes unless '--allow-dirty' is explicitly passed."
        )

    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=git_root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if res.returncode != 0:
            if "not a git repository" in res.stderr.lower():
                return False, (
                    "Target is not within a Git repository. A clean Git worktree is required "
                    "for automated fixes unless '--allow-dirty' is explicitly passed."
                )
            return False, f"Failed to check git status at '{git_root}': {res.stderr.strip()}"

        output = res.stdout.strip()
        if output:
            return False, (
                f"Git worktree at '{git_root}' has uncommitted changes. "
                "Commit or stash them before running 'fix --safe', or pass '--allow-dirty'."
            )
        return True, f"Git worktree at '{git_root}' is clean."
    except Exception as e:
        return False, f"Git status check encountered an error: {e}"
