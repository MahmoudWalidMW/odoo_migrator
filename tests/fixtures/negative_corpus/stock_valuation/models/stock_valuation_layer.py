from odoo import fields, models

class StockValuationLayer(models.Model):
    _inherit = "stock.valuation.layer"

    custom_audit_trail = fields.Char(string="Valuation Audit Note")
