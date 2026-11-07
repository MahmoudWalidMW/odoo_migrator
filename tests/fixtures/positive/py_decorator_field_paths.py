from odoo import api, models


class MoveLineExtension(models.Model):
    _inherit = "stock.move.line"

    @api.onchange("qty_done")
    def _onchange_qty_done(self):
        return True

    @api.constrains("reserved_uom_qty")
    def _check_reserved(self):
        return True
