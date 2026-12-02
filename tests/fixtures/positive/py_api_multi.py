from odoo import api, models


class LegacyMultiModel(models.Model):
    _name = "legacy.multi.model"

    @api.multi
    def compute_multi(self):
        for rec in self:
            rec.name = "multi"
