import odoo.addons.decimal_precision as dp
from odoo import fields, models


class DecimalPrecisionModel(models.Model):
    _name = "decimal.precision.model"

    price = fields.Float(string="Price", digits=dp.get_precision("Product Price"))
