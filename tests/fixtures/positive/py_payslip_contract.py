class HrPayroll(models.Model):
    _inherit = "hr.payslip"

    @api.depends("contract_id", "employee_id")
    def _compute_not_in_contracts(self):
        contract = record.contract_id
