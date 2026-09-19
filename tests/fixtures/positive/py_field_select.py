from odoo import fields, models


class FieldSelectModel(models.Model):
    _name = "field.select.model"

    code = fields.Char(string="Code", select=True)
