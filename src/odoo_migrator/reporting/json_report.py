"""Deterministic JSON report generator and loader with atomic write semantics."""

import json
import os
from pathlib import Path
import tempfile
from typing import Any

from odoo_migrator.domain.report import MigrationReport

_PROTECTED_TREES: set[str] = set()


def register_protected_tree(path: str | Path | None) -> None:
    """Register a path that must never be written to or modified."""
    if path:
        _PROTECTED_TREES.add(str(Path(path).resolve()))


def is_protected_reference_tree(path: Path | str) -> bool:
    """Check if resolved path points into a protected Odoo reference tree."""
    resolved_path = Path(path).resolve()
    for p in _PROTECTED_TREES:
        if resolved_path.is_relative_to(Path(p).resolve()):
            return True
    env_paths = os.environ.get("ODOO_PROTECTED_TREES", "")
    for p in env_paths.split(os.pathsep):
        norm_p = p.strip()
        if norm_p and resolved_path.is_relative_to(Path(norm_p).resolve()):
            return True
    _protected_dir_names = frozenset({
        "odoo14", "odoo15", "odoo16", "odoo17", "odoo18", "odoo19",
        "enterprise-14.0", "enterprise-15.0", "enterprise-16.0",
        "enterprise-17.0", "enterprise-18.0", "enterprise-19.0",
        "odoo_versions",
    })
    resolved_lower_parts = {part.lower() for part in resolved_path.parts}
    if resolved_lower_parts & _protected_dir_names:
        return True
    return False


def assert_safe_write_target(path: Path) -> None:
    """Ensure output file is never written into protected Odoo reference source trees."""
    if is_protected_reference_tree(path):
        resolved = str(path.resolve())
        raise PermissionError(
            f"Writing into protected Odoo reference directory is strictly forbidden: {resolved}"
        )


def serialize_report_to_json(report: MigrationReport, indent: int = 2) -> str:
    """Serialize a MigrationReport to a deterministic JSON string."""
    report.sort_findings()
    report.compute_summary()
    data = report.to_dict()
    return json.dumps(data, indent=indent, sort_keys=False) + "\n"


def write_json_report(report: MigrationReport, output_path: str | Path, indent: int = 2) -> Path:
    """
    Write a MigrationReport deterministically to a JSON file using atomic replacement.
    Guarantees no partial JSON files on crash or interrupt.
    """
    path = Path(output_path).resolve()
    assert_safe_write_target(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    content = serialize_report_to_json(report, indent=indent)

    # Atomic write pattern in same directory
    fd, tmp_path_str = tempfile.mkstemp(
        prefix=f".{path.name}.tmp_",
        dir=path.parent,
        text=True,
    )
    tmp_path = Path(tmp_path_str)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    return path


def read_json_report(input_path: str | Path) -> dict[str, Any]:
    """Read a JSON report from disk."""
    path = Path(input_path)
    if not path.exists():
        raise FileNotFoundError(f"Report file not found: {input_path}")
    content = path.read_text(encoding="utf-8")
    return json.loads(content)
