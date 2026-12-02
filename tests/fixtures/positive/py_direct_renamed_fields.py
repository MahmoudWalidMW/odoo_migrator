from odoo import models


class PaymentExtension(models.Model):
    _inherit = "account.payment"

    def _legacy_date(self):
        return self.payment_date


class MoveLineExtension(models.Model):
    _inherit = "account.move.line"

    def _legacy_taxes(self, vals):
        return vals.get("invoice_line_tax_ids")
