"""Target source index cache management with fingerprint validation."""

import hashlib
import json
from pathlib import Path
import subprocess
from typing import Any

from odoo_migrator.target_index.models import TargetIndexData


def compute_tree_fingerprint(root_path: Path | str) -> tuple[str, str]:
    """
    Compute a stable fingerprint for a target source tree.
    Returns (fingerprint_hash, strategy).
    Prefers git HEAD when available; falls back to deterministic SHA-256 content hashing
    of all relevant target source files (__manifest__.py, *.py, *.xml).
    """
    p = Path(root_path).resolve()
    if not p.exists():
        return "", "missing"

    # Strategy 1: Git HEAD
    try:
        git_dir = p / ".git"
        if git_dir.exists():
            res = subprocess.run(
                ["git", "-C", str(p), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip(), "git_head"
    except Exception:
        pass

    # Strategy 2: Deterministic SHA-256 content hashing of all relevant source files
    return compute_content_fallback_fingerprint(p), "content_hash"


def compute_content_fallback_fingerprint(root_dir: Path) -> str:
    """
    Compute deterministic SHA-256 fingerprint from all relevant target source files:
    __manifest__.py, *.py, *.xml.
    Uses relative POSIX paths and file content hashes.
    Ignores tests, test files, and generated directories.
    """
    entries: list[tuple[str, str]] = []

    for file_path in root_dir.rglob("*"):
        if not file_path.is_file():
            continue

        rel_parts = file_path.relative_to(root_dir).parts
        # Exclude tests, generated, and version control directories
        if any(part in ("tests", "test", "__pycache__", ".git", "node_modules", "coverage") for part in rel_parts):
            continue

        fname = file_path.name
        if fname.startswith("test_") or fname == "tests.py":
            continue

        # Include manifests, python source, and xml files
        is_manifest = (fname == "__manifest__.py")
        is_py = fname.endswith(".py")
        is_xml = fname.endswith(".xml")

        if not (is_manifest or is_py or is_xml):
            continue

        rel_path = "/".join(rel_parts)
        try:
            content = file_path.read_bytes()
            content_hash = hashlib.sha256(content).hexdigest()
            entries.append((rel_path, content_hash))
        except OSError:
            continue

    entries.sort(key=lambda x: x[0])

    master_hasher = hashlib.sha256()
    for rel_path, c_hash in entries:
        master_hasher.update(f"{rel_path}:{c_hash}\n".encode("utf-8"))

    return master_hasher.hexdigest()


def save_index_cache(data: TargetIndexData, cache_path: Path | str) -> Path:
    """Save TargetIndexData deterministically to disk."""
    out_path = Path(cache_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data.to_dict(), indent=2, sort_keys=False) + "\n"
    out_path.write_text(content, encoding="utf-8")
    return out_path


def load_index_cache(cache_path: Path | str) -> TargetIndexData | None:
    """Load TargetIndexData from cache file if it exists and is valid."""
    path = Path(cache_path).resolve()
    if not path.exists():
        return None
    try:
        content = path.read_text(encoding="utf-8")
        raw = json.loads(content)
        if raw.get("metadata", {}).get("schema_version") != 1:
            return None
        return TargetIndexData.from_dict(raw)
    except Exception:
        return None


def is_cache_valid(
    cached_data: TargetIndexData,
    community_fingerprint: str,
    enterprise_fingerprint: str | None = None,
) -> bool:
    """Check if cached index matches current source tree fingerprints."""
    meta = cached_data.metadata
    if meta.community_fingerprint != community_fingerprint:
        return False
    if enterprise_fingerprint is not None:
        if meta.enterprise_fingerprint != enterprise_fingerprint:
            return False
    return True


def get_target_index_fingerprint(
    target_data_or_meta: Any,
) -> tuple[str | None, str]:
    """
    Derive the canonical target index fingerprint and coverage status.
    Returns: (canonical_fingerprint, coverage_status)
    coverage_status is one of: 'complete', 'community_only', 'unknown'.
    """
    if target_data_or_meta is None:
        return None, "unknown"

    meta = getattr(target_data_or_meta, "metadata", target_data_or_meta)
    c_fp = getattr(meta, "community_fingerprint", None)
    e_fp = getattr(meta, "enterprise_fingerprint", None)
    is_complete = getattr(meta, "is_complete_target", False)

    if not c_fp:
        return None, "unknown"

    if is_complete and e_fp:
        return f"{c_fp}:{e_fp}", "complete"

    return c_fp, "community_only"
