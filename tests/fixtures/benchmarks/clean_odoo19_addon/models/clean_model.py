from odoo import api, fields, models

class CleanModel(models.Model):
    _name = "clean.model"
    _description = "Clean Model"

    name = fields.Char(string="Name", index=True)

    @api.depends("name")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f"Clean: {rec.name}"
