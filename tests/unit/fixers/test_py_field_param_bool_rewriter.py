"""Unit tests for the Python boolean parameter string-to-literal rewriter."""

from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.fixers.models import FixStatus, PatchPlan
from odoo_migrator.fixers.rewriters.py_simple_rewriters import generate_py_field_param_bool_string_patch
from odoo_migrator.rules.starter_rules import PY19_FIELD_PARAM_BOOL_STRING


def make_finding(file_path: str = "models/db_backup.py", line: int = 5) -> Finding:
    return Finding(
        id=f"PY19_BOOL:{file_path}:{line}",
        rule_id="PY19-FIELD-PARAM-BOOL-STRING-001",
        file_path=file_path,
        start_line=line,
        end_line=line,
        fingerprint=f"fp_{line}",
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="String literal used for boolean field attribute in Python",
        message="Property should be a boolean",
        suggestion="Replace string literal with boolean",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )


def test_py_field_param_bool_string_to_literal():
    code = (
        "class DbBackup(models.Model):\n"
        "    _name = 'db.backup'\n"
        "    folder = fields.Char('Backup Directory', help='Absolute path', required='True', default='/odoo/backups')\n"
    )
    finding = make_finding(line=3)
    plan = generate_py_field_param_bool_string_patch(finding, PY19_FIELD_PARAM_BOOL_STRING, code, {})
    assert isinstance(plan, PatchPlan)
    assert len(plan.edits) == 1

    transformed = plan.apply_in_memory(code)
    assert "required=True" in transformed
    assert "required='True'" not in transformed


def test_py_field_param_bool_string_false():
    code = (
        "class DbBackup(models.Model):\n"
        "    _name = 'db.backup'\n"
        "    folder = fields.Char('Backup Directory', readonly='False')\n"
    )
    finding = make_finding(line=3)
    plan = generate_py_field_param_bool_string_patch(finding, PY19_FIELD_PARAM_BOOL_STRING, code, {})
    assert isinstance(plan, PatchPlan)
    assert len(plan.edits) == 1

    transformed = plan.apply_in_memory(code)
    assert "readonly=False" in transformed
    assert "readonly='False'" not in transformed
