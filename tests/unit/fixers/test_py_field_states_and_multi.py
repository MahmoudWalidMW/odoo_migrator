"""Unit tests for PY17-FIELD-PARAM-STATES-001 and PY16-DECO-API-MULTI-001 fixers."""

from pathlib import Path
import pytest

from odoo_migrator.domain.finding import Finding
from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.fixers.engine import FixEngine
from odoo_migrator.fixers.models import FixStatus
from odoo_migrator.rules.starter_rules import PY16_DECORATOR_API_MULTI, PY17_FIELD_PARAM_STATES


def test_fix_py_field_states_single_line(tmp_path: Path):
    py_file = tmp_path / "models.py"
    py_file.write_text(
        "from odoo import fields, models\n\n"
        "class MyModel(models.Model):\n"
        "    _name = 'my.model'\n"
        "    name = fields.Char(string=\"Name\", states={'done': [('readonly', True)], 'cancel': [('readonly', True)]})\n"
    )

    finding = Finding(
        id="PY17:models.py:5",
        rule_id="PY17-FIELD-PARAM-STATES-001",
        file_path=str(py_file),
        start_line=5,
        end_line=5,
        fingerprint="fp_states_1",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Removed states param",
        message="Removed states param",
        suggestion="Remove states param",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )

    engine = FixEngine()
    original = py_file.read_bytes()
    proposed, plan = engine.propose(finding)
    assert proposed.status is FixStatus.SKIPPED_UNSAFE
    assert plan is None
    assert not proposed.diff
    result = engine.apply(finding, allow_dirty=True)
    assert result.status is FixStatus.SKIPPED_UNSAFE
    assert not result.changed
    assert py_file.read_bytes() == original

    fixed_text = py_file.read_text()
    assert 'states=' in fixed_text
    assert PY17_FIELD_PARAM_STATES.fix_policy is FixPolicy.MANUAL
    assert PY17_FIELD_PARAM_STATES.fix_risk is FixRisk.SEMANTIC


def test_fix_py_field_states_multiline(tmp_path: Path):
    py_file = tmp_path / "models_multi.py"
    py_file.write_text(
        "from odoo import fields, models\n\n"
        "class MyModel(models.Model):\n"
        "    _name = 'my.model'\n"
        "    partner_id = fields.Many2one(\n"
        "        'res.partner',\n"
        "        string=\"Partner\",\n"
        "        states={'done': [('readonly', True)], 'cancel': [('readonly', True)]},\n"
        "    )\n"
    )

    finding = Finding(
        id="PY17:models_multi.py:5",
        rule_id="PY17-FIELD-PARAM-STATES-001",
        file_path=str(py_file),
        start_line=5,
        end_line=9,
        fingerprint="fp_states_multi",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Removed states param",
        message="Removed states param",
        suggestion="Remove states param",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )

    engine = FixEngine()
    original = py_file.read_bytes()
    proposed, plan = engine.propose(finding)
    assert proposed.status is FixStatus.SKIPPED_UNSAFE
    assert plan is None
    assert not proposed.diff
    result = engine.apply(finding, allow_dirty=True)
    assert result.status is FixStatus.SKIPPED_UNSAFE
    assert not result.changed
    assert py_file.read_bytes() == original

    fixed_text = py_file.read_text()
    assert 'states=' in fixed_text
    assert "string=\"Partner\"," in fixed_text
    assert "partner_id = fields.Many2one(" in fixed_text


def test_fix_py_api_multi_decorator(tmp_path: Path):
    py_file = tmp_path / "multi_model.py"
    py_file.write_text(
        "from odoo import api, models\n\n"
        "class LegacyMultiModel(models.Model):\n"
        "    _name = 'legacy.multi.model'\n\n"
        "    @api.multi\n"
        "    def compute_multi(self):\n"
        "        for rec in self:\n"
        "            rec.name = 'multi'\n"
    )

    finding = Finding(
        id="PY16:multi_model.py:6",
        rule_id="PY16-DECO-API-MULTI-001",
        file_path=str(py_file),
        start_line=6,
        end_line=7,
        fingerprint="fp_api_multi",
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        scope=Scope.RUNTIME,
        title="Removed @api.multi decorator",
        message="Removed @api.multi decorator",
        suggestion="Remove @api.multi",
        fix_policy=FixPolicy.SAFE_AUTO,
        fix_risk=FixRisk.MECHANICAL,
    )

    engine = FixEngine()
    result = engine.apply(finding, allow_dirty=True)
    assert result.changed is True

    fixed_text = py_file.read_text()
    assert "@api.multi" not in fixed_text
    assert "    def compute_multi(self):" in fixed_text
