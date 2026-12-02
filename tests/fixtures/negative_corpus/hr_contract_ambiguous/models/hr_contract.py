from odoo import fields, models

class HrContract(models.Model):
    _inherit = "hr.contract"

    custom_wage_type = fields.Selection(
        [("hourly", "Hourly"), ("monthly", "Monthly")],
        string="Custom Wage Classification",
    )
