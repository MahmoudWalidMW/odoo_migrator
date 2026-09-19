from odoo import api, models

class SaleOrder(models.Model):
    _inherit = "sale.order"

    @api.model
    def create(self, vals):
        vals["note"] = "Custom created"
        return super(SaleOrder, self).create(vals)
