"""Loader for incident knowledge records."""

import json
from pathlib import Path
from typing import Any

from odoo_migrator.incidents.schema import IncidentRecord


def load_incident_from_dict(data: dict[str, Any]) -> IncidentRecord:
    """Load a single IncidentRecord from a dictionary."""
    return IncidentRecord.from_dict(data)


def load_incidents_from_file(path: str | Path) -> list[IncidentRecord]:
    """Load incident records from a JSON file."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Incident file not found: {p}")
    content = p.read_text(encoding="utf-8")
    data = json.loads(content)
    if isinstance(data, list):
        return [load_incident_from_dict(item) for item in data]
    if isinstance(data, dict):
        return [load_incident_from_dict(data)]
    raise ValueError("Invalid incident file structure (expected JSON array or object)")
