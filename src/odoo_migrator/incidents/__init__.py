"""Incident domain package."""

from odoo_migrator.incidents.loader import (
    load_incident_from_dict,
    load_incidents_from_file,
)
from odoo_migrator.incidents.schema import IncidentLifecycle, IncidentRecord

__all__ = [
    "IncidentLifecycle",
    "IncidentRecord",
    "load_incident_from_dict",
    "load_incidents_from_file",
]
