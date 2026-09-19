from odoo import http


class JsonrpcRouteController(http.Controller):

    @http.route("/api/modern/endpoint", type="jsonrpc", auth="user")
    def modern_endpoint(self, **kwargs):
        return {"status": "ok"}
