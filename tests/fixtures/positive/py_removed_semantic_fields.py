from odoo import models


class SaleExtension(models.Model):
    _inherit = "sale.order"

    def _legacy_analytic(self):
        return self.analytic_account_id
