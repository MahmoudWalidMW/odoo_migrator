from odoo import api, models


class ModernModel(models.Model):
    _name = "modern.model"

    @api.model
    def compute_modern(self):
        return True
