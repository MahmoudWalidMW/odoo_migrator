"""Deterministic JSON report generator and loader with atomic write semantics."""

import json
import os
from pathlib import Path
import tempfile
from typing import Any

from odoo_migrator.domain.report import MigrationReport

PROTECTED_SOURCE_TREES = (
    "/home/mahmoudwalid/odoo_workspace/odoo_versions/v19/odoo19",
    "/home/mahmoudwalid/odoo_workspace/odoo_versions/v19/enterprise-19.0",
)


def assert_safe_write_target(path: Path) -> None:
    """Ensure output file is never written into protected Odoo reference source trees."""
    resolved = str(path.resolve())
    for protected in PROTECTED_SOURCE_TREES:
        if resolved.startswith(protected):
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
