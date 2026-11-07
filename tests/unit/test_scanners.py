from odoo_migrator.scanners import JavaScriptScanner, ManifestScanner, PythonScanner, XmlScanner

def kinds(observations): return {x.kind for x in observations}

def test_python_scanner_is_ast_based_and_reports_structure():
    source='''# self.env["fake"]\ns = "fields.Char()"\nclass A(models.Model):\n _name = "x.a"\n _inherit = ["mail.thread"]\n partner_id = fields.Many2one("res.partner", related="user_id.partner_id")\n @api.model\n def go(self, value):\n  self.env["res.partner"].search([])\n  return self.partner_id.name\n data = {"x": 1}\n domain = [("name", "=", "x")]\n'''
    found=PythonScanner.scan_text(source,"x","models/a.py")
    assert {"MODEL_DECLARATION","FIELD","FUNCTION","ENV_MODEL_LOOKUP","ATTRIBUTE_ACCESS","DICTIONARY","DOMAIN"} <= kinds(found)
    assert not any(x.data.get("model")=="fake" for x in found)

def test_python_syntax_failure_is_explicit():
    assert kinds(PythonScanner.scan_text("def broken(:", "x", "bad.py")) == {"SOURCE_PARSE_ERROR"}

def test_xml_strict_structure_and_comments():
    source='''<odoo><!-- <field name="fake"/> --><record id="v" model="ir.ui.view"><field name="inherit_id" ref="base.view_partner_form"/><field name="arch" type="xml"><form><field name="name" attrs="{}" invisible="x"/><xpath expr="//field[@name='name']" position="after"/></form></field></record><template id="t"><t t-if="x" t-foreach="xs" t-field="x.name"/></template></odoo>'''
    found=XmlScanner.scan_text(source,"x","views/x.xml")
    assert {"XML_RECORD","XML_FIELD","VIEW_INHERIT_ID","VIEW_NODE","XPATH","QWEB_TEMPLATE","QWEB_IF","QWEB_FOREACH","QWEB_FIELD"} <= kinds(found)
    assert all(x.data.get("name") != "fake" for x in found)
    assert kinds(XmlScanner.scan_text("<odoo>","x","bad.xml")) == {"SOURCE_PARSE_ERROR"}

def test_manifest_and_js_asset_scope():
    assert "MANIFEST_ASSETS" in kinds(ManifestScanner.scan({"assets":{"web.assets_backend":["static/src/js/a.js"]},"depends":["base"]},"x"))
    assert JavaScriptScanner.scan_text("odoo.define('x', function (require) {});", "x", "static/description/js/bootstrap.min.js", "description")[0].scope == "description"
    vendor=JavaScriptScanner.scan_text("odoo.define('x', function () {});", "x", "static/lib/vendor.min.js", "vendor", True)[0]
    assert vendor.scope == "vendor" and vendor.data["runtime_referenced"]
    assert JavaScriptScanner.scan_text("// odoo.define('x')", "x", "static/src/js/a.js", "runtime") == []

def test_field_comodel_and_domain_safety():
    found = PythonScanner.scan_text('name=fields.Char("Name")\na=fields.Many2one(comodel_name="res.partner")\nb=fields.Many2many(dynamic_model)\nd={"x": 1}\ne=[]\nf=["|", ("name", "=", "x"), ("active", "=", True)]', "x", "models/x.py")
    fields={x.data["name"]: x for x in found if x.kind == "FIELD"}
    assert fields["name"].data["comodel"] is None
    assert fields["a"].data["comodel"] == "res.partner"
    assert fields["b"].certainty.value == "unknown"
    assert len([x for x in found if x.kind == "DOMAIN"]) == 1


def test_python_scanner_supports_annotated_fields_and_model_identity():
    source = '''
class Employee(models.Model):
    _name: str = "hr.employee"
    version_id: fields.Many2one = fields.Many2one("hr.version")
'''
    found = PythonScanner.scan_text(source, "hr_custom", "models/employee.py")
    field = next(item for item in found if item.kind == "FIELD")
    assert field.context["model_name"] == "hr.employee"
    assert field.data["name"] == "version_id"
    assert field.data["comodel"] == "hr.version"

def test_js_literals_comments_and_lines_are_ignored():
    source='// odoo.define("fake")\n/* require("fake") */\nconst a = "odoo.define(\\\'fake\\\')";\nconst url="https://x";\n/* multi\n line */\nodoo.define("real", function () {});'
    found=JavaScriptScanner.scan_text(source,"x","static/src/js/x.js", "runtime")
    assert [x.kind for x in found] == ["ODOO_DEFINE"] and found[0].span.line == 7

def test_xml_selectors_keep_owning_inherited_view_context():
    text='''<odoo><record id="one" model="ir.ui.view"><field name="model">res.partner</field><field name="inherit_id" ref="base.one"/><field name="arch" type="xml"><xpath expr="//a" position="after"/></field></record><record id="two" model="ir.ui.view"><field name="model">sale.order</field><field name="inherit_id" ref="sale.two"/><field name="arch" type="xml"><field name="x" position="before"/></field></record></odoo>'''
    found=XmlScanner.scan_text(text,"x","views/x.xml")
    xpath=next(x for x in found if x.kind == "XPATH")
    field=next(x for x in found if x.kind == "XML_FIELD" and x.data["position"])
    assert xpath.context["view_xmlid"] == "one" and xpath.context["parent_xmlid"] == "base.one"
    assert field.context["view_xmlid"] == "two" and field.context["view_model"] == "sale.order"

def test_orchestrator_scans_50_modules_and_10000_files_deterministically(tmp_path):
    from odoo_migrator.scanners import ScannerOrchestrator
    output=[]
    for number in range(50):
        root=tmp_path / f"addon_{number:02d}"; root.mkdir()
        for file_number in range(200):
            path=root / f"m_{file_number:03d}.py"; path.write_text("value = 1\n", encoding="utf-8")
        (root / "__manifest__.py").write_text("{'name': 'x', 'assets': {}}", encoding="utf-8")
    scanner=ScannerOrchestrator()
    output, diagnostics = scanner.scan_addons([tmp_path])
    assert not diagnostics and len({item.module for item in output}) == 50
    assert [item.module for item in output] == sorted(item.module for item in output)
    assert scanner.counters == {"manifest_parses": 50, "asset_maps": 50, "modules": 50}
    repeat, diagnostics = ScannerOrchestrator().scan_addons([tmp_path])
    assert not diagnostics and [item.to_dict() for item in output] == [item.to_dict() for item in repeat]
