from odoo import api, fields, models


class AccountPayment(models.Model):
    _inherit = "account.payment"

    demo_amount = fields.Monetary(compute="_compute_demo_amount", currency_field="company_currency_id")

    @api.depends("move_id.line_ids", "move_id.line_ids.matched_credit_ids")
    def _compute_demo_amount(self):
        for rec in self:
            rec.demo_amount = sum(rec.move_id.line_ids.mapped("balance"))
