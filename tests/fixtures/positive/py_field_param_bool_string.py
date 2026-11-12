from odoo import fields, models


class TestModel(models.Model):
    _name = "test.model"

    folder = fields.Char("Folder", required="True", readonly="False", store="True")
