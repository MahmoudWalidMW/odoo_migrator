from odoo import fields, models, api


class Example(models.Model):
    _name = "x.example"
    stored_value = fields.Integer(compute="_compute_values", store=True)
    transient_value = fields.Integer(compute="_compute_values", store=False)

    @api.depends("name")
    def _compute_values(self):
        for record in self:
            record.stored_value = 1
            record.transient_value = 1
