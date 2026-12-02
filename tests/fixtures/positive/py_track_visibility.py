from odoo import fields, models


class ExampleTrack(models.Model):
    _name = "x.track.example"
    _description = "Track Example"

    name = fields.Char(track_visibility="onchange")
