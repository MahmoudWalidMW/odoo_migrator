from odoo.tools import email_re
from odoo import models


class TestEmailModel(models.Model):
    _name = "test.email.model"

    def check_email(self, email):
        return bool(email_re.match(email))
