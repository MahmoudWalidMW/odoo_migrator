from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    custom_account_id = fields.Many2one("account.account", string="Custom Account")
