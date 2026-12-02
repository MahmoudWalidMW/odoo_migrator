from odoo import fields, models

class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    tax_ids = fields.Many2many(
        "account.tax",
        string="Taxes",
        help="Valid modern tax relation",
    )
