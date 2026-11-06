from odoo.exceptions import UserError, ValidationError, Warning
from odoo import models


class TestWarningModel(models.Model):
    _name = "test.warning.model"

    def test_method(self):
        raise Warning("This is a warning")
