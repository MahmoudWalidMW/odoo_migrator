from odoo import models


class PartnerActionModel(models.Model):
    _name = "partner.action.model"

    def action_open_partners(self):
        return {
            "type": "ir.actions.act_window",
            "name": "Partners",
            "res_model": "res.partner",
            "view_mode": "tree,form",
        }
