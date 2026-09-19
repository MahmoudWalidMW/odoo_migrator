from odoo import fields, models

class CustomRecord(models.Model):
    _name = "custom.record"
    _description = "Custom Record"

    state = fields.Char(string="State")

    def action_confirm(self):
        for record in self:
            record.state = "confirmed"
