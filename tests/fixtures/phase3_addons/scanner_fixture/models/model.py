from odoo import api, fields, models

# self.env["fake.model"]
text = "fields.Many2one('fake.model')"

class ScannerModel(models.Model):
    _name = "scanner.model"
    _inherit = ["mail.thread"]
    _inherits = {"res.partner": "partner_id"}
    name = fields.Char("Name")
    partner_id = fields.Many2one(comodel_name="res.partner")
    children_ids = fields.One2many("scanner.child", "parent_id")
    dynamic_id = fields.Many2one(get_dynamic_model())
    related_name = fields.Char(related="partner_id.name")

    @api.model
    def create_value(self, value, *, flag=False):
        self.env["res.partner"].search([])
        return self.partner_id.name

    payload = {"key": 1}
    domain = ["|", ("name", "=", "x"), ("active", "=", True)]
