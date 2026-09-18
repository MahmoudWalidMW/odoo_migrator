"""Unit tests for safe manifest parser."""

from pathlib import Path
from odoo_migrator.discovery.manifests import parse_manifest


def test_parse_valid_manifest(tmp_path: Path):
    manifest_content = """# -*- coding: utf-8 -*-
{
    'name': 'Custom CRM Extension',
    'version': '16.0.1.0.0',
    'author': 'Acme Corp',
    'license': 'LGPL-3',
    'application': True,
    'installable': True,
    'depends': ['base', 'crm', 'sale'],
    'data': [
        'security/ir.model.access.csv',
        'views/crm_lead_views.xml',
    ],
    'demo': [
        'demo/demo_leads.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'custom_crm/static/src/js/lead_kanban.js',
            'custom_crm/static/src/scss/lead.scss',
        ]
    },
    'external_dependencies': {
        'python': ['phonenumbers'],
    }
}
"""
    manifest_file = tmp_path / "__manifest__.py"
    manifest_file.write_text(manifest_content, encoding="utf-8")

    parsed = parse_manifest(manifest_file)
    assert parsed.is_valid is True
    assert parsed.name == "Custom CRM Extension"
    assert parsed.version == "16.0.1.0.0"
    assert parsed.author == "Acme Corp"
    assert parsed.license == "LGPL-3"
    assert parsed.application is True
    assert parsed.installable is True
    assert parsed.depends == ["base", "crm", "sale"]
    assert "security/ir.model.access.csv" in parsed.data
    assert "demo/demo_leads.xml" in parsed.demo
    assert len(parsed.get_runtime_assets()) == 2
    assert "custom_crm/static/src/js/lead_kanban.js" in parsed.get_runtime_assets()
    assert parsed.external_dependencies == {"python": ["phonenumbers"]}
    assert len(parsed.diagnostics) == 0


def test_parse_manifest_with_expressions(tmp_path: Path):
    manifest_content = """
{
    'name': 'Concatenated ' + 'Module Name',
    'version': '1.0',
    'depends': ['base'] + ['mail'],
}
"""
    manifest_file = tmp_path / "__manifest__.py"
    manifest_file.write_text(manifest_content, encoding="utf-8")

    parsed = parse_manifest(manifest_file)
    assert parsed.is_valid is True
    assert parsed.name == "Concatenated Module Name"
    assert parsed.depends == ["base", "mail"]


def test_parse_manifest_with_assignment(tmp_path: Path):
    manifest_content = """
manifest = {
    'name': 'Assigned Module',
    'version': '16.0',
}
"""
    manifest_file = tmp_path / "__manifest__.py"
    manifest_file.write_text(manifest_content, encoding="utf-8")

    parsed = parse_manifest(manifest_file)
    assert parsed.is_valid is True
    assert parsed.name == "Assigned Module"


def test_unsafe_dynamic_code_in_manifest_rejected(tmp_path: Path):
    # Manifest attempting dangerous code execution
    marker_file = tmp_path / "danger.txt"
    manifest_content = f"""
import os
os.system("touch {marker_file}")
{{
    'name': 'Malicious Module',
    'version': '1.0',
}}
"""
    manifest_file = tmp_path / "__manifest__.py"
    manifest_file.write_text(manifest_content, encoding="utf-8")

    parsed = parse_manifest(manifest_file)
    # The file should NEVER be executed
    assert not marker_file.exists()
    assert parsed.is_valid is False
    assert len(parsed.diagnostics) == 1
    assert parsed.diagnostics[0].code == "MANIFEST_STATIC_EVAL_FAILED"
    assert "Execution of arbitrary manifest code is prohibited" in parsed.diagnostics[0].message


def test_syntax_error_in_manifest(tmp_path: Path):
    manifest_file = tmp_path / "__manifest__.py"
    manifest_file.write_text("{'name': 'Unterminated string}", encoding="utf-8")

    parsed = parse_manifest(manifest_file)
    assert parsed.is_valid is False
    assert len(parsed.diagnostics) == 1
    assert parsed.diagnostics[0].code == "MANIFEST_STATIC_EVAL_FAILED"
