from odoo import fields, models


class Example(models.Model):
    _name = "x.example"
    legacy = fields.Char(website_form_blacklisted=True)
