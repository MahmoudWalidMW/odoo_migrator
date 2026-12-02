from odoo import fields, models


class AccountHolderDemo(models.Model):
    _name = "account.holder.demo"
    _description = "Demo Account Holder"

    custom_account_id = fields.Many2one(
        "account.account",
        domain="[('deprecated', '=', False), ('account_type', '!=', 'off_balance')]",
    )
    allowed_account_ids = fields.Many2many(
        "account.account",
        domain=[("deprecated", "=", True)],
    )
