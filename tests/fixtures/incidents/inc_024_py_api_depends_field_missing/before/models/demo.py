from odoo import api, fields, models


class AccountPayment(models.Model):
    _inherit = "account.payment"

    demo_amount = fields.Monetary(compute="_compute_demo_amount", currency_field="company_currency_id")

    @api.depends("line_ids", "line_ids.matched_credit_ids")
    def _compute_demo_amount(self):
        for rec in self:
            rec.demo_amount = sum(rec.line_ids.mapped("balance"))
