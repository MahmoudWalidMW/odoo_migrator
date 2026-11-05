from odoo import fields, models


class ModernConstraintModel(models.Model):
    _name = "modern.constraint.model"

    code = fields.Char(string="Code")

    _code_uniq = models.Constraint("unique(code)", "The code must be unique!")
