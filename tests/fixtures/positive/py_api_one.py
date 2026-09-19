from odoo import api, models


class LegacyOneModel(models.Model):
    _name = "legacy.one.model"

    @api.one
    def compute_legacy(self):
        self.name = "computed"
