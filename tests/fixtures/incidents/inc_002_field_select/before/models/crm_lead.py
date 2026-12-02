from odoo import fields, models

class CrmLead(models.Model):
    _inherit = "crm.lead"

    customer_code = fields.Char(string="Customer Code", select=True)
