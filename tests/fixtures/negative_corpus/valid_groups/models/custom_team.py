from odoo import fields, models

class CustomTeam(models.Model):
    _name = "custom.team"
    _description = "Custom Team"

    group_ids = fields.Many2many(
        "res.partner",
        string="Partner Groups",
        help="Valid business field on custom model unrelated to security access groups",
    )
