from odoo import fields, models

class StockInventoryLine(models.Model):
    _name = "stock.inventory.line"

    product_uom_id = fields.Many2one("uom.uom", domain="[('category_id', '=', product_uom_category_id)]")
    product_uom_category_id = fields.Many2one(string="Uom category", related="product_uom_id.category_id", readonly=True)
