from odoo import models

# Note: @api.one was removed in Odoo 13
class CommentOneModel(models.Model):
    _name = "comment.one.model"

    def do_action(self):
        # Do not use @api.one here
        pass
