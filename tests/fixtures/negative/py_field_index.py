from odoo import fields, models


class FieldIndexModel(models.Model):
    _name = "field.index.model"

    code = fields.Char(string="Code", index=True)
