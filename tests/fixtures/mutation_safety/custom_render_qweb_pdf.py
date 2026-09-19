class CustomPdfHelper:
    """Non-report helper class that happens to define a _render_qweb_pdf method."""
    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        return b"%PDF-1.4 custom data"
