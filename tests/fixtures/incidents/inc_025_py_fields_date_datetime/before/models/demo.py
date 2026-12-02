from odoo import fields, models


class DemoWizard(models.TransientModel):
    _name = "demo.wizard"
    _description = "Demo Wizard"

    date = fields.Date(string="Date", default=fields.date.today(), required=True)
    dt = fields.Datetime(string="Datetime", default=fields.datetime.now())
