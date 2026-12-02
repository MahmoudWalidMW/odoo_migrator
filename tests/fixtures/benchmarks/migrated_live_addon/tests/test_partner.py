from odoo.tests.common import TransactionCase

class TestPartner(TransactionCase):
    def test_activation(self):
        partner = self.env["res.partner"].create({"name": "Test Partner"})
        partner.action_activate()
        self.assertEqual(partner.membership_status, "active")
