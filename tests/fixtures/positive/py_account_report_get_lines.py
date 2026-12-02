from odoo import models


class AccountReportInherit(models.Model):
    _inherit = "account.report"

    def _get_lines(self, options, all_column_groups_expression_totals=None):
        return super(AccountReportInherit, self)._get_lines(options, all_column_groups_expression_totals)
