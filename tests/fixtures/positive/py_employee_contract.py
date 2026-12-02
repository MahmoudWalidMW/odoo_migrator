from odoo import api, models


class EmployeeExtension(models.Model):
    _inherit = "hr.employee"

    @api.depends("contract_id.wage")
    def _compute_contract_amount(self):
        for employee in self:
            employee.contract_amount = employee.contract_id.wage
