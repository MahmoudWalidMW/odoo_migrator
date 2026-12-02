from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    custom_account_id = fields.Many2one("account.account", string="Custom Account")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    custom_account_id = fields.Many2one(related="company_id.custom_account_id", readonly=False)
