"""Unit tests for target Python AST indexer."""

from pathlib import Path
from odoo_migrator.target_index.models import SourceOrigin
from odoo_migrator.target_index.python_indexer import index_python_file


def test_index_python_models_and_inheritance(tmp_path: Path):
    code = """
from odoo import models, fields, api

class ResPartner(models.Model):
    _name = "res.partner"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _inherits = {"res.users": "user_id"}
    _description = "Contact"

    name = fields.Char(string="Name", required=True)
    parent_id = fields.Many2one("res.partner", string="Related Company")
    email = fields.Char(related="parent_id.email")

    @api.model
    def create(self, vals):
        return super().create(vals)

    @api.constrains('name')
    def _check_name(self):
        pass

class ResPartnerCustom(models.Model):
    _inherit = "res.partner"

    custom_code = fields.Char("Custom Code")

    def action_custom(self, *args, **kwargs):
        pass
"""
    py_file = tmp_path / "partner.py"
    py_file.write_text(code, encoding="utf-8")

    models: dict = {}
    fields: dict = {}
    methods: dict = {}
    diagnostics: list = []

    index_python_file(
        file_path=py_file,
        rel_path="base/models/partner.py",
        module_name="base",
        origin=SourceOrigin.COMMUNITY,
        models=models,
        fields=fields,
        methods=methods,
        diagnostics=diagnostics,
    )

    assert "res.partner" in models
    assert len(models["res.partner"]) == 2  # Base definition + extension
    m1 = models["res.partner"][0]
    assert m1.class_name == "ResPartner"
    assert m1.inherits_raw == ["mail.thread", "mail.activity.mixin"]
    assert m1.delegates == {"res.users": "user_id"}
    assert m1.description == "Contact"

    # Fields
    p_fields = fields["res.partner"]
    assert "name" in p_fields
    assert p_fields["name"][0].field_type == "Char"
    assert p_fields["name"][0].required is True
    assert p_fields["name"][0].string == "Name"

    assert "parent_id" in p_fields
    assert p_fields["parent_id"][0].field_type == "Many2one"
    assert p_fields["parent_id"][0].comodel == "res.partner"

    assert "email" in p_fields
    assert p_fields["email"][0].related == "parent_id.email"

    assert "custom_code" in p_fields
    assert p_fields["custom_code"][0].string == "Custom Code"

    # Methods
    p_methods = methods["res.partner"]
    assert "create" in p_methods
    assert p_methods["create"][0].parameters == ["self", "vals"]
    assert any("@api.model" in d for d in p_methods["create"][0].decorators)

    assert "_check_name" in p_methods
    assert any("api.constrains" in d for d in p_methods["_check_name"][0].decorators)

    assert "action_custom" in p_methods
    assert p_methods["action_custom"][0].parameters == ["self", "*args", "**kwargs"]

    assert len(diagnostics) == 0


def test_index_python_syntax_error(tmp_path: Path):
    bad_py = tmp_path / "bad.py"
    bad_py.write_text("def broken(: pass", encoding="utf-8")

    models: dict = {}
    fields: dict = {}
    methods: dict = {}
    diagnostics: list = []

    index_python_file(
        file_path=bad_py,
        rel_path="mod/bad.py",
        module_name="mod",
        origin=SourceOrigin.COMMUNITY,
        models=models,
        fields=fields,
        methods=methods,
        diagnostics=diagnostics,
    )

    assert len(diagnostics) == 1
    assert diagnostics[0]["code"] == "TARGET_PYTHON_SYNTAX_ERROR"


def test_index_python_annotated_model_and_field_assignments(tmp_path: Path):
    code = '''
from odoo import fields, models

class Employee(models.Model):
    _name: str = "hr.employee"
    _inherit: str = "hr.employee.base"
    version_id: fields.Many2one = fields.Many2one("hr.version", related="employee_id.version_id")
'''
    py_file = tmp_path / "employee.py"
    py_file.write_text(code, encoding="utf-8")
    models: dict = {}
    fields: dict = {}
    methods: dict = {}
    diagnostics: list = []

    index_python_file(
        file_path=py_file,
        rel_path="hr/models/employee.py",
        module_name="hr",
        origin=SourceOrigin.COMMUNITY,
        models=models,
        fields=fields,
        methods=methods,
        diagnostics=diagnostics,
    )

    assert diagnostics == []
    assert "hr.employee" in models
    assert fields["hr.employee"]["version_id"][0].comodel == "hr.version"
    assert fields["hr.employee"]["version_id"][0].related == "employee_id.version_id"
