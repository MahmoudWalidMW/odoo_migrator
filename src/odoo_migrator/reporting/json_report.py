"""Deterministic JSON report generator and loader."""

import json
from pathlib import Path
from typing import Any

from odoo_migrator.domain.report import MigrationReport


def serialize_report_to_json(report: MigrationReport, indent: int = 2) -> str:
    """Serialize a MigrationReport to a deterministic JSON string."""
    report.sort_findings()
    report.compute_summary()
    data = report.to_dict()
    return json.dumps(data, indent=indent, sort_keys=False) + "\n"


def write_json_report(report: MigrationReport, output_path: str | Path, indent: int = 2) -> Path:
    """Write a MigrationReport deterministically to a JSON file."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = serialize_report_to_json(report, indent=indent)
    path.write_text(content, encoding="utf-8")
    return path


def read_json_report(input_path: str | Path) -> dict[str, Any]:
    """Read a JSON report from disk."""
    path = Path(input_path)
    if not path.exists():
        raise FileNotFoundError(f"Report file not found: {input_path}")
    content = path.read_text(encoding="utf-8")
    return json.loads(content)
