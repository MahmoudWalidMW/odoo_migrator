from odoo import api, models


class ExampleFieldsViewGet(models.Model):
    _name = "x.fvg.example"
    _description = "Fields View Get Example"

    @api.model
    def fields_view_get(self, view_id=None, view_type="form", toolbar=False, submenu=False):
        return super().fields_view_get(view_id=view_id, view_type=view_type, toolbar=toolbar, submenu=submenu)
