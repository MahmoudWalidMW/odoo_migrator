from odoo import models

class StockRule(models.Model):
    _inherit = "stock.rule"

    def _get_custom_procurement_group(self, values):
        return values.get("group_id")
