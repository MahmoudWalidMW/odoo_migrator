from odoo import api, fields, models

class CustomRecord(models.Model):
    _name = "custom.record"
    _description = "Custom Record"

    state = fields.Char(string="State")

    @api.one
    def action_confirm(self):
        self.state = "confirmed"
