"""Git working tree safety checks for automated fixers."""

import os
from pathlib import Path
import subprocess

from odoo_migrator.reporting.json_report import is_protected_reference_tree


READONLY_REFERENCE_PATHS: tuple[str, ...] = (
    "odoo14",
    "odoo15",
    "odoo16",
    "odoo17",
    "odoo18",
    "odoo19",
    "enterprise-14.0",
    "enterprise-15.0",
    "enterprise-16.0",
    "enterprise-17.0",
    "enterprise-18.0",
    "enterprise-19.0",
    "odoo_versions",
)


def subprocess_no_window_kwargs() -> dict[str, int]:
    """Return CREATE_NO_WINDOW kwargs on Windows so GUI/frozen runs do not flash console windows."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def _is_readonly_reference_tree(path: Path | str) -> bool:
    """Ensure no Git command is ever invoked against extracted reference source trees."""
    if is_protected_reference_tree(path):
        return True
    resolved_parts = {part.lower() for part in Path(path).resolve().parts}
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


def check_git_clean(
    target_path: Path | str,
    allow_dirty: bool = False,
    clean_cache: dict[Path, tuple[bool, str]] | None = None,
) -> tuple[bool, str]:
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

    if clean_cache is not None and git_root in clean_cache:
        return clean_cache[git_root]

    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=git_root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            **subprocess_no_window_kwargs(),
        )
        if res.returncode != 0:
            if "not a git repository" in res.stderr.lower():
                result = (
                    False,
                    "Target is not within a Git repository. A clean Git worktree is required "
                    "for automated fixes unless '--allow-dirty' is explicitly passed.",
                )
            else:
                result = (False, f"Failed to check git status at '{git_root}': {res.stderr.strip()}")
        else:
            output = res.stdout.strip()
            if output:
                result = (
                    False,
                    f"Git worktree at '{git_root}' has uncommitted changes. "
                    "Commit or stash them before running 'fix --safe', or pass '--allow-dirty'.",
                )
            else:
                result = (True, f"Git worktree at '{git_root}' is clean.")
        if clean_cache is not None:
            clean_cache[git_root] = result
        return result
    except Exception as e:
        return False, f"Git status check encountered an error: {e}"
