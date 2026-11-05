from odoo import fields, models


class ValidPartnerExtension(models.Model):
    _inherit = "res.partner"

    company_link_id = fields.Many2one("res.company", string="Company Link")
