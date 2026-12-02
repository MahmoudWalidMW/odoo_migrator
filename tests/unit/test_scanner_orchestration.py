from pathlib import Path
import shutil

from odoo_migrator.discovery.addons import discover_addons
from odoo_migrator.discovery.file_scope import classify_file
from odoo_migrator.scanners import ScannerOrchestrator
from odoo_migrator.scanners.orchestrator import AssetKind, ScanContext


FIXTURES = Path(__file__).parents[1] / "fixtures" / "phase3_addons"


def test_discovery_manifest_scope_and_assets_are_reused():
    scanner = ScannerOrchestrator()
    observations, diagnostics = scanner.scan_addons([FIXTURES])
    assert not diagnostics
    assert scanner.counters == {"manifest_parses": 1, "asset_maps": 1, "modules": 1}
    assert {item.kind for item in observations} >= {"MODEL_DECLARATION", "FIELD", "DOMAIN", "XPATH", "QWEB_IF", "ODOO_DEFINE", "REQUIRE", "WIDGET_EXTEND", "PUBLIC_WIDGET", "IMPORT"}
    by_file = {item.file: item for item in observations if item.kind == "ODOO_DEFINE"}
    assert by_file["static/src/js/custom.js"].scope == classify_file("static/src/js/custom.js", {"demo/data.xml"}, {"static/src/js/custom.js", "static/lib/vendor.min.js"}).scope.value
    assert by_file["static/lib/vendor.min.js"].scope == "vendor" and by_file["static/lib/vendor.min.js"].data["runtime_referenced"]
    assert by_file["static/description/js/bootstrap.min.js"].scope == "description"
    assert all(item.scope == "demo" for item in observations if item.file == "demo/data.xml")
    assert {(item.file, item.kind) for item in observations} >= {("models/broken.py", "SOURCE_PARSE_ERROR"), ("views/broken.xml", "SOURCE_PARSE_ERROR")}


def test_orchestration_is_root_independent_and_manifest_errors_propagate(tmp_path):
    left, right = tmp_path / "left", tmp_path / "right"
    shutil.copytree(FIXTURES, left)
    shutil.copytree(FIXTURES, right)
    scanner = ScannerOrchestrator()
    first, first_diagnostics = scanner.scan_addons([left])
    second, second_diagnostics = scanner.scan_addons([right])
    assert not first_diagnostics and not second_diagnostics
    assert [item.to_dict() for item in first] == [item.to_dict() for item in second]
    manifest = left / "broken" / "__manifest__.py"; manifest.parent.mkdir(); manifest.write_text("x = dangerous()", encoding="utf-8")
    _, diagnostics = scanner.scan_addons([left])
    assert any(getattr(item, "code", "") == "MANIFEST_STATIC_EVAL_FAILED" for item in diagnostics)


def test_discovery_object_is_primary_module_input():
    module = discover_addons([FIXTURES]).modules["scanner_fixture"]
    observations, diagnostics = ScannerOrchestrator().scan_discovered_module(module)
    assert not diagnostics and observations[0].module == "scanner_fixture"


def test_asset_declarations_are_conservative_and_manifest_keys_are_explicit(tmp_path):
    addon = tmp_path / "my_module"; addon.mkdir()
    (addon / "static/src/js").mkdir(parents=True)
    for name in ("a", "pre", "before", "after", "replacement", "other"):
        (addon / f"static/src/js/{name}.js").write_text(f"odoo.define('{name}', function () {{}});", encoding="utf-8")
    (addon / "__manifest__.py").write_text("{'name': 'x', 'assets': {'web.assets_backend': ['static/src/js/a.js', 'my_module/static/src/js/pre.js', 'other_module/static/src/js/other.js', 'static/src/**/*.js', 'my_module/static/src/**/*.js', 'other_module/static/src/**/*.js', ('prepend', 'my_module/static/src/js/pre.js'), ('before', 'web/static/src/x.js', 'my_module/static/src/js/before.js'), ('after', 'web/static/src/x.js', 'my_module/static/src/js/after.js'), ('replace', 'web/static/src/x.js', 'my_module/static/src/js/replacement.js'), ('include', 'web._assets_helpers'), ('remove', 'web/static/src/old.js')]}}", encoding="utf-8")
    module = discover_addons([tmp_path]).modules["my_module"]
    context = ScanContext.from_module(module)
    assert {"static/src/js/a.js", "static/src/js/pre.js"} <= context.asset_files
    assert "other_module/static/src/js/other.js" not in context.asset_files
    assert [item.kind for item in context.asset_declarations].count(AssetKind.DIRECTIVE) == 6
    observations, diagnostics = ScannerOrchestrator().scan_discovered_module(module)
    assert not diagnostics
    references = {item.file: item.data["runtime_referenced"] for item in observations if item.kind == "ODOO_DEFINE"}
    assert all(references[f"static/src/js/{name}.js"] for name in ("a", "pre", "before", "after", "replacement"))
    assert references["static/src/js/other.js"]  # local glob, never cross-module path coercion
    assert "MANIFEST_EXTERNAL_DEPENDENCIES" not in {item.kind for item in observations}


def test_scan_config_scope_matrix_and_ignored_scopes(tmp_path):
    """ScanConfig flags control test/demo/vendor/description scanning and populate ignored_scopes."""
    from odoo_migrator.analysis import run_migration_scan
    from odoo_migrator.config import Config, MigrationConfig, ProjectConfig, ScanConfig
    from odoo_migrator.domain.enums import Impact, Scope

    addon = tmp_path / "sample_mod"
    (addon / "tests").mkdir(parents=True)
    (addon / "demo").mkdir(parents=True)
    (addon / "static/lib/vendor_pkg").mkdir(parents=True)
    (addon / "static/description").mkdir(parents=True)
    (addon / "__manifest__.py").write_text(
        "{'name': 'Sample', 'version': '19.0.1.0.0', 'demo': ['demo/demo.xml']}",
        encoding="utf-8",
    )
    (addon / "tests/test_sample.py").write_text(
        "from odoo import api, models\n"
        "class TestModel(models.Model):\n"
        "    _name = 'test.sample'\n"
        "    @api.model\n"
        "    def create(self, vals):\n"
        "        return super().create(vals)\n",
        encoding="utf-8",
    )
    (addon / "demo/demo.xml").write_text(
        "<odoo><record id='d1' model='ir.ui.view'><field name='arch' type='xml'>"
        "<tree><field name='name'/></tree></field></record></odoo>",
        encoding="utf-8",
    )
    (addon / "static/lib/vendor_pkg/lib.js").write_text("odoo.define('v', function(){});", encoding="utf-8")
    (addon / "static/description/index.html").write_text("<section>Demo</section>", encoding="utf-8")

    # 1. Default config: includes test + demo, skips vendor + description
    cfg_default = Config(
        project=ProjectConfig(addons_paths=[str(tmp_path)]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )
    report_default, _ = run_migration_scan(cfg_default)
    assert set(report_default.ignored_scopes) == {"description", "vendor"}
    assert any(f.scope is Scope.TEST for f in report_default.findings)
    assert any(f.scope is Scope.DEMO for f in report_default.findings)
    assert not any(f.scope in (Scope.TEST, Scope.DEMO) and f.impact is Impact.BLOCKER for f in report_default.findings)

    # 2. Exclude tests & demo, include vendor & description
    cfg_inverted = Config(
        project=ProjectConfig(addons_paths=[str(tmp_path)]),
        migration=MigrationConfig(from_version=16, to_version=19),
        scan=ScanConfig(
            include_tests=False,
            include_demo=False,
            include_vendor=True,
            include_description_assets=True,
        ),
    )
    report_inv, _ = run_migration_scan(cfg_inverted)
    assert set(report_inv.ignored_scopes) == {"demo", "test"}
    assert not any(f.scope in (Scope.TEST, Scope.DEMO) for f in report_inv.findings)
