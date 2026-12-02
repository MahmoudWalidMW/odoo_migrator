from odoo import models


class PurchaseLineExtension(models.Model):
    _inherit = "purchase.order.line"

    def _get_uom_name(self):
        return self.product_uom.name
