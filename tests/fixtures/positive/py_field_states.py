from odoo import fields, models


class FieldStatesModel(models.Model):
    _name = "field.states.model"

    name = fields.Char(string="Name", states={"draft": [("readonly", False)]})
