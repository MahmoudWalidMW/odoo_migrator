from odoo import api, models

class SaleOrder(models.Model):
    _inherit = "sale.order"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals["note"] = "Custom created"
        return super().create(vals_list)
