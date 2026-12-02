from odoo import fields, models


class AccountHolderDemo(models.Model):
    _name = "account.holder.demo"
    _description = "Demo Account Holder"

    company_id = fields.Many2one("res.company")
    custom_account_id = fields.Many2one(
        "account.account",
        domain="[('company_ids', '=', company_id), ('account_type', '!=', 'off_balance')]",
    )
    allowed_account_ids = fields.Many2many(
        "account.account",
        domain=[("company_ids", "=", 1)],
    )
