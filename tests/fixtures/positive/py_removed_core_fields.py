from odoo import models


class MoveExtension(models.Model):
    _inherit = "stock.move"

    def _legacy_grouping(self):
        return self.move_ids_without_package
