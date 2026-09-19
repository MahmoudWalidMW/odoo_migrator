from odoo import fields, models

class VehicleFleet(models.Model):
    _name = "vehicle.fleet"
    _description = "Vehicle Fleet"

    # Field named mobile on unrelated non-partner model must not trigger customer mobile rewrites
    mobile = fields.Char(string="Mobile Unit ID")
