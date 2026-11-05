from odoo import models


class PartnerModernActionModel(models.Model):
    _name = "partner.modern.action.model"

    def action_open_partners(self):
        return {
            "type": "ir.actions.act_window",
            "name": "Partners",
            "res_model": "res.partner",
            "view_mode": "list,form",
        }
