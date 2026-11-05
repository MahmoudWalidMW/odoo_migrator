from odoo import models


class LegacyDisplayModel(models.Model):
    _name = "legacy.display.model"

    def name_get(self):
        return [(rec.id, f"Record {rec.id}") for rec in self]
