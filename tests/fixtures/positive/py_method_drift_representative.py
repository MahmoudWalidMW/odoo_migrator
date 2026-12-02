from odoo import models


class DriftExtension(models.Model):
    _inherit = "stock.move"

    def _attendance_action_change(self): pass
    def read_group(self): pass
    def _prepare_move_line_default_vals(self): pass
    def _prepare_reconciliation_single_partial(self): pass
    def is_purchase_document(self): pass
    def _get_inventory_move_values(self): pass
    def _apply_inventory(self): pass
    def _get_lines(self): pass
    def _dynamic_lines_generator(self): pass
    def _run_fifo(self): pass
    def product_price_update_before_done(self): pass
    def _prepare_account_move_vals(self): pass
    def _prepare_account_move_line(self): pass
    def _prepare_in_svl_vals(self): pass
    def _prepare_out_svl_vals(self): pass
    def _compute_tax_id(self): pass
    def _compute_base_price(self): pass
