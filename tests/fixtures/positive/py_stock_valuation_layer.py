from odoo import models, fields


class StockValuationLayerExtension(models.Model):
    _inherit = "stock.valuation.layer"

    analytic_distribution = fields.Json(string="Analytic Distribution")
