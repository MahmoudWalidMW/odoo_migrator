from odoo import models


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def _get_label(self):
        for rec in self:
            if rec.memo:
                return rec.memo
        return ''
