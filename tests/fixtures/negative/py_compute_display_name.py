from odoo import api, models


class ModernDisplayModel(models.Model):
    _name = "modern.display.model"

    @api.depends("name")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f"Record {rec.id}"
