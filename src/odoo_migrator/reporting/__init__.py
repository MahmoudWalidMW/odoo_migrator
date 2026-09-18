"""Deterministic reporting components."""

from odoo_migrator.reporting.console import render_console_report
from odoo_migrator.reporting.json_report import (
    read_json_report,
    serialize_report_to_json,
    write_json_report,
)

__all__ = [
    "read_json_report",
    "render_console_report",
    "serialize_report_to_json",
    "write_json_report",
]
