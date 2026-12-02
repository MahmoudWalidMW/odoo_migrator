from odoo import models


class StockMoveExtension(models.Model):
    _inherit = "stock.move"

    def _action_done(self, extra_flag=False):
        return super()._action_done()
