"""Target source index cache management with fingerprint validation."""

import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any

from odoo_migrator.target_index.models import TargetIndexData

_STAT_TO_CONTENT_FP_MEM: dict[tuple[str, str], str] = {}


def _subprocess_no_window_kwargs() -> dict[str, int]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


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
                **_subprocess_no_window_kwargs(),
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip(), "git_head"
    except Exception:
        pass

    # Strategy 2: Deterministic SHA-256 content hashing of all relevant source files
    return compute_content_fallback_fingerprint(p), "content_hash"


def _stat_cache_file(stat_cache_dir: Path | None) -> Path | None:
    if stat_cache_dir is not None:
        return Path(stat_cache_dir) / ".tree_fp_cache.json"
    default_dir = Path.cwd() / ".odoo-migrator" / "cache"
    if default_dir.parent.is_dir():
        return default_dir / ".tree_fp_cache.json"
    return None


def compute_content_fallback_fingerprint(root_dir: Path, stat_cache_dir: Path | None = None) -> str:
    """
    Compute deterministic SHA-256 fingerprint from all relevant target source files:
    __manifest__.py, *.py, *.xml.
    Uses a stat-digest cache (never writing inside `root_dir`) so unchanged trees skip re-reading files.
    """
    resolved_root = str(root_dir.resolve())
    matched_files: list[tuple[str, Path, os.stat_result]] = []

    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames[:] = [
            d for d in dirnames if d not in ("tests", "test", "__pycache__", ".git", "node_modules", "coverage")
        ]
        dp = Path(dirpath)
        rel_dir_parts = dp.relative_to(root_dir).parts
        for fname in filenames:
            if fname.startswith("test_") or fname == "tests.py":
                continue
            if not (fname == "__manifest__.py" or fname.endswith((".py", ".xml"))):
                continue
            fpath = dp / fname
            if not fpath.is_file():
                continue
            try:
                st = fpath.stat()
            except OSError:
                continue
            rel_path = "/".join((*rel_dir_parts, fname))
            matched_files.append((rel_path, fpath, st))

    matched_files.sort(key=lambda x: x[0])

    stat_hasher = hashlib.sha256()
    for rel_path, _, st in matched_files:
        stat_hasher.update(f"{rel_path}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
    stat_digest = stat_hasher.hexdigest()

    mem_cached = _STAT_TO_CONTENT_FP_MEM.get((resolved_root, stat_digest))
    if mem_cached is not None:
        return mem_cached

    sc_file = _stat_cache_file(stat_cache_dir)
    disk_cache: dict[str, dict[str, str]] = {}
    if sc_file is not None and sc_file.is_file():
        try:
            raw_sc = json.loads(sc_file.read_text(encoding="utf-8"))
            if isinstance(raw_sc, dict):
                disk_cache = raw_sc
                rec = disk_cache.get(resolved_root)
                if isinstance(rec, dict) and rec.get("stat_digest") == stat_digest and isinstance(rec.get("content_fp"), str):
                    fp_val = rec["content_fp"]
                    _STAT_TO_CONTENT_FP_MEM[(resolved_root, stat_digest)] = fp_val
                    return fp_val
        except Exception:
            disk_cache = {}

    master_hasher = hashlib.sha256()
    for rel_path, file_path, _ in matched_files:
        try:
            content = file_path.read_bytes()
        except OSError:
            continue
        c_hash = hashlib.sha256(content).hexdigest()
        master_hasher.update(f"{rel_path}:{c_hash}\n".encode("utf-8"))

    content_fp = master_hasher.hexdigest()
    _STAT_TO_CONTENT_FP_MEM[(resolved_root, stat_digest)] = content_fp
    if sc_file is not None:
        try:
            sc_file.parent.mkdir(parents=True, exist_ok=True)
            disk_cache[resolved_root] = {"stat_digest": stat_digest, "content_fp": content_fp}
            tmp_fd, tmp_name = tempfile.mkstemp(dir=sc_file.parent, prefix=".tmp_treefp_")
            try:
                with os.fdopen(tmp_fd, "w", encoding="utf-8") as stream:
                    stream.write(json.dumps(disk_cache, sort_keys=True))
                os.replace(tmp_name, sc_file)
            except Exception:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise
        except Exception:
            pass
    return content_fp


def save_index_cache(data: TargetIndexData, cache_path: Path | str) -> Path:
    """Save TargetIndexData atomically and compactly to disk."""
    out_path = Path(cache_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data.to_dict(), separators=(",", ":"), ensure_ascii=False) + "\n"
    tmp_fd, tmp_name = tempfile.mkstemp(dir=out_path.parent, prefix=f".tmp_{out_path.name}_")
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.replace(tmp_name, out_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return out_path


def load_index_cache(cache_path: Path | str) -> TargetIndexData | None:
    """Load TargetIndexData from .json or .json.gz cache file if it exists and is valid."""
    path = Path(cache_path).resolve()
    if not path.exists():
        return None
    try:
        if path.name.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as gz_stream:
                raw = json.load(gz_stream)
        else:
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

    if is_complete and getattr(meta, "edition", "auto") == "community":
        return c_fp, "complete"

    return c_fp, "community_only"
