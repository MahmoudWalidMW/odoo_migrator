from odoo import fields, models


class DemoVoucher(models.Model):
    _name = "demo.voucher"
    _description = "Demo Voucher"

    payment_ids = fields.One2many("account.payment", "demo_voucher_id", string="Payments")


class AccountPayment(models.Model):
    _inherit = "account.payment"

    demo_voucher_id = fields.Many2one("demo.voucher", string="Voucher")
