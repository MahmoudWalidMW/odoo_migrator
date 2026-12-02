from odoo import models


class AttendanceExtension(models.Model):
    _inherit = "hr.employee"

    def _attendance_action_change(self):
        return super()._attendance_action_change()
