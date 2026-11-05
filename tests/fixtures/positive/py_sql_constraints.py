from odoo import fields, models


class LegacyConstraintModel(models.Model):
    _name = "legacy.constraint.model"

    code = fields.Char(string="Code")

    _sql_constraints = [
        ("code_uniq", "unique(code)", "The code must be unique!"),
    ]
