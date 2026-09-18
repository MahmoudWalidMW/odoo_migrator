{
    "name": "Scanner fixture",
    "version": "16.0.1.0.0",
    "depends": ["base"],
    "data": ["views/views.xml"],
    "demo": ["demo/data.xml"],
    "assets": {"web.assets_backend": ["static/src/js/custom.js", "static/lib/vendor.min.js"]},
    "installable": True,
    "external_dependencies": {"python": ["lxml"]},
}
