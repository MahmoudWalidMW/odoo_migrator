from odoo import fields, models


class LegacyAccountExtension(models.Model):
    _inherit = "account.removed.legacy.model"

    legacy_link_id = fields.Many2one("account.also.removed.model", string="Legacy Link")
