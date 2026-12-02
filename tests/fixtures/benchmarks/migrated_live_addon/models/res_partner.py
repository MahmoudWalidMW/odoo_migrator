from odoo import api, fields, models

class ResPartner(models.Model):
    _inherit = "res.partner"

    membership_status = fields.Selection(
        [("active", "Active"), ("pending", "Pending")],
        string="Membership Status",
        default="pending",
    )

    def action_activate(self):
        for rec in self:
            rec.membership_status = "active"
