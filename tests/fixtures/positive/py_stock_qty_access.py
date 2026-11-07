from odoo import models


class MoveLineExtension(models.Model):
    _inherit = "stock.move.line"

    def _legacy_qty(self):
        return self.qty_done
