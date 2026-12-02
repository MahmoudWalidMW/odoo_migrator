from odoo import http


class JsonRouteController(http.Controller):

    @http.route("/api/legacy/json", type="json", auth="user")
    def json_endpoint(self, **kwargs):
        return {"result": "ok"}
