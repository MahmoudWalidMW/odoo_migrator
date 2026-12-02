from odoo import fields, models


class FieldNoStatesModel(models.Model):
    _name = "field.no.states.model"

    name = fields.Char(string="Name", readonly=True)
