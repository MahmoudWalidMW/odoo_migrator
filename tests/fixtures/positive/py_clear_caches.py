class IrConfigParameter(models.Model):
    _inherit = "ir.config_parameter"

    def write(self, vals):
        self.clear_caches()
        return super().write(vals)
