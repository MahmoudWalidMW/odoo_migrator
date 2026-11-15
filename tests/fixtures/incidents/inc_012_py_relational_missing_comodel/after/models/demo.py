from odoo import fields, models


class DemoWizard(models.TransientModel):
    _name = "demo.wizard"

    company_id = fields.Many2one("res.company", groups="")
