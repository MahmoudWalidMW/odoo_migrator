"""Isolated workspace management and cryptographic immutability guards.

Guarantees:
1. Original customer project and upstream Odoo trees are registered read-only.
2. Original customer project SHA-256 manifest is verified before and after every step.
3. All mutations occur exclusively inside `<campaign_dir>/working_addons/`.
4. `baseline_addons/` preserves an unpatched copy for fresh-copy rule verification.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess

from odoo_migrator.reporting.json_report import (
    is_protected_reference_tree,
    register_protected_tree,
)

from .config import CampaignConfig


class FatalSourceIntegrityError(RuntimeError):
    """Raised when the original customer source directory is modified in any way."""


IGNORED_DIR_NAMES = frozenset({".git", "__pycache__", ".pytest_cache", ".odoo-migrator", ".idea"})


def compute_directory_manifest(root: str | Path) -> dict[str, str]:
    """Compute a deterministic relative_path -> sha256 manifest of a directory."""
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise FileNotFoundError(f"Directory not found: {root_path}")

    files_map: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIR_NAMES)
        for fname in sorted(filenames):
            if fname.endswith((".pyc", ".pyo")):
                continue
            fpath = Path(dirpath) / fname
            if fpath.is_symlink():
                continue
            rel = fpath.relative_to(root_path).as_posix()
            digest = hashlib.sha256(fpath.read_bytes()).hexdigest()
            files_map[rel] = digest
    return files_map


def compute_tree_digest(manifest: dict[str, str]) -> str:
    """Compute a single composite SHA-256 digest from a file manifest."""
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _copy_clean_addons_tree(src: Path, dst: Path) -> None:
    def _ignore(directory: str, contents: list[str]) -> set[str]:
        ignored = {c for c in contents if c in IGNORED_DIR_NAMES or c.endswith((".pyc", ".pyo"))}
        for item in contents:
            p = Path(directory) / item
            if p.is_symlink():
                ignored.add(item)
        return ignored

    shutil.copytree(src, dst, symlinks=False, ignore=_ignore)


def _set_tree_writable(root: Path, writable: bool) -> None:
    if not root.exists():
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dpath = Path(dirpath)
        mode = dpath.stat().st_mode
        dpath.chmod(mode | stat.S_IWUSR if writable else mode & ~stat.S_IWUSR & ~stat.S_IWGRP & ~stat.S_IWOTH)
        for fname in filenames:
            fpath = dpath / fname
            if not fpath.is_symlink():
                fmode = fpath.stat().st_mode
                fpath.chmod(
                    fmode | stat.S_IWUSR if writable else fmode & ~stat.S_IWUSR & ~stat.S_IWGRP & ~stat.S_IWOTH
                )


class WorkspaceManager:
    """Manages isolated campaign copies and protects customer/upstream directories."""

    def __init__(self, config: CampaignConfig) -> None:
        self.config = config
        self.customer_path = Path(config.customer_addons_path).resolve()
        self.campaign_dir = Path(config.campaign_dir).resolve()
        self.baseline_dir = config.baseline_addons_dir.resolve()
        self.working_dir = config.working_addons_dir.resolve()
        self.snapshot_file = self.campaign_dir / "customer_snapshot.json"
        self._register_protections()

    def _register_protections(self) -> None:
        register_protected_tree(self.customer_path)
        if self.config.env.community_path:
            register_protected_tree(self.config.env.community_path)
        if self.config.env.enterprise_path:
            register_protected_tree(self.config.env.enterprise_path)
        for v_env in self.config.env.versions.values():
            if v_env.community_path:
                register_protected_tree(v_env.community_path)
            if v_env.enterprise_path:
                register_protected_tree(v_env.enterprise_path)

    def _assert_safe_working_dir(self) -> None:
        if self.working_dir == self.customer_path or self.working_dir.is_relative_to(self.customer_path):
            raise PermissionError(
                f"Working directory '{self.working_dir}' must not reside inside customer path '{self.customer_path}'"
            )
        if self.customer_path.is_relative_to(self.working_dir):
            raise PermissionError(
                f"Customer path '{self.customer_path}' must not reside inside working directory '{self.working_dir}'"
            )
        if is_protected_reference_tree(self.working_dir):
            raise PermissionError(
                f"Working directory '{self.working_dir}' resolves inside a protected reference tree"
            )

    def initialize(self) -> tuple[str, str]:
        """Create isolated baseline and Git-backed working copies and write migrator config."""
        if not self.customer_path.is_dir():
            raise FileNotFoundError(f"Customer addons path does not exist: {self.customer_path}")
        self._assert_safe_working_dir()
        self.campaign_dir.mkdir(parents=True, exist_ok=True)

        customer_manifest = compute_directory_manifest(self.customer_path)
        customer_digest = compute_tree_digest(customer_manifest)
        self.snapshot_file.write_text(
            json.dumps(
                {
                    "customer_addons_path": str(self.customer_path),
                    "tree_sha256": customer_digest,
                    "files": customer_manifest,
                },
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )

        if self.baseline_dir.exists():
            _set_tree_writable(self.baseline_dir, True)
            shutil.rmtree(self.baseline_dir)
        _copy_clean_addons_tree(self.customer_path, self.baseline_dir)
        _set_tree_writable(self.baseline_dir, False)

        self.reset_working_copy_from_baseline()
        self._write_migrator_toml()
        self.verify_customer_integrity()
        working_digest = self.compute_working_tree_digest()
        return customer_digest, working_digest

    def _write_migrator_toml(self) -> None:
        env = self.config.env
        report_out = (self.campaign_dir / "latest_static_report.json").as_posix()
        toml_lines = [
            "[project]",
            f"addons_paths = [{json.dumps(self.working_dir.as_posix())}]",
            "",
            "[migration]",
            f"from_version = {int(env.from_version)}",
            f"to_version = {int(env.to_version)}",
            "",
            "[target]",
            f"community_path = {json.dumps(env.community_path)}",
        ]
        if env.enterprise_path:
            toml_lines.append(f"enterprise_path = {json.dumps(env.enterprise_path)}")
        toml_lines.extend(
            [
                "",
                "[scan]",
                "include_tests = true",
                "include_demo = true",
                "include_vendor = false",
                "include_description_assets = true",
                "",
                "[output]",
                f"json_report = {json.dumps(report_out)}",
                "",
            ]
        )
        self.config.migrator_config_path.write_text("\n".join(toml_lines), encoding="utf-8")

    def reset_working_copy_from_baseline(self) -> str:
        """Reset `working_addons/` cleanly from immutable `baseline_addons/` and initialize Git."""
        self._assert_safe_working_dir()
        if not self.baseline_dir.is_dir():
            raise FileNotFoundError(f"Baseline directory missing: {self.baseline_dir}")
        if self.working_dir.exists():
            _set_tree_writable(self.working_dir, True)
            shutil.rmtree(self.working_dir)
        _copy_clean_addons_tree(self.baseline_dir, self.working_dir)
        _set_tree_writable(self.working_dir, True)
        self._init_working_git_repo()
        return self.compute_working_tree_digest()

    def _init_working_git_repo(self) -> None:
        for cmd in (
            ["git", "init", "-q"],
            ["git", "config", "user.email", "campaign@odoo-migrator.local"],
            ["git", "config", "user.name", "Odoo Migrator Campaign Runner"],
            ["git", "add", "-A"],
            ["git", "commit", "-q", "-m", "Initial baseline snapshot", "--allow-empty"],
        ):
            subprocess.run(cmd, cwd=self.working_dir, check=True, capture_output=True, text=True)

    def commit_working_copy(self, message: str) -> bool:
        """Commit any staged/unstaged changes in `working_addons/` if dirty."""
        self._assert_safe_working_dir()
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=self.working_dir,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if not status:
            return False
        subprocess.run(["git", "add", "-A"], cwd=self.working_dir, check=True, capture_output=True, text=True)
        subprocess.run(
            ["git", "commit", "-q", "-m", message],
            cwd=self.working_dir,
            check=True,
            capture_output=True,
            text=True,
        )
        return True

    def is_working_git_clean(self) -> bool:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=self.working_dir,
            check=True,
            capture_output=True,
            text=True,
        )
        return not bool(res.stdout.strip())

    def compute_working_tree_digest(self) -> str:
        return compute_tree_digest(compute_directory_manifest(self.working_dir))

    def verify_customer_integrity(self) -> str:
        """Verify that the customer's original addons folder is byte-for-byte unchanged."""
        if not self.snapshot_file.is_file():
            raise FatalSourceIntegrityError(f"Missing customer snapshot file: {self.snapshot_file}")
        expected = json.loads(self.snapshot_file.read_text(encoding="utf-8"))
        current_manifest = compute_directory_manifest(self.customer_path)
        current_digest = compute_tree_digest(current_manifest)
        if current_digest != expected["tree_sha256"]:
            raise FatalSourceIntegrityError(
                f"CRITICAL: Original customer project at '{self.customer_path}' was modified! "
                f"Expected SHA-256 {expected['tree_sha256']}, got {current_digest}."
            )
        return current_digest
