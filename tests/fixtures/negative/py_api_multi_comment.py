from odoo import models

# Note: @api.multi was removed in Odoo 13
class CommentMultiModel(models.Model):
    _name = "comment.multi.model"

    def do_action(self):
        # Do not use @api.multi here
        pass
