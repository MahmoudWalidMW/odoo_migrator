from odoo import fields, models


class ModernFieldsModel(models.Model):
    _name = "modern.fields.model"

    name = fields.Char(string="Name")
