from odoo import fields, models


class PosExtension(models.Model):
    _name = "x.pos.extension"

    pos_config_id = fields.Many2one("pos.config")
