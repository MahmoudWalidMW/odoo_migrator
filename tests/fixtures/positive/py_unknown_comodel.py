from odoo import fields, models

class AssignEmployeePos(models.Model):
    _name = "assign.employee.pos"

    pos_config_id = fields.Many2one("pos.config", required=True)
