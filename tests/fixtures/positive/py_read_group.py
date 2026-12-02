from odoo import api, models


class ExampleReadGroup(models.Model):
    _name = "x.read.group.example"
    _description = "Read Group Example"

    @api.model
    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):
        return super().read_group(domain, fields, groupby, offset=offset, limit=limit, orderby=orderby, lazy=lazy)
