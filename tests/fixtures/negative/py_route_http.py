from odoo import http


class HttpRouteController(http.Controller):

    @http.route("/api/web/page", type="http", auth="public")
    def web_page(self, **kwargs):
        return "Hello World"
