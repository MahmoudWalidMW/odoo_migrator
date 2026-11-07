from odoo import models


class StockReport(models.Model):
    _name = "x.stock.report"

    def _legacy_query(self):
        self.env.cr.execute("SELECT id, qty_done FROM stock_move_line")
        self.env.cr.execute(f"SELECT payment_date FROM account_payment WHERE id = {self.id}")
