"""Unit tests for file scope classifier."""

from odoo_migrator.domain.enums import Scope
from odoo_migrator.discovery.file_scope import classify_file


def test_classify_runtime_files():
    runtime_paths = [
        "my_module/models/res_partner.py",
        "my_module/controllers/main.py",
        "my_module/wizard/transient.py",
        "my_module/report/parser.py",
        "my_module/views/partner_views.xml",
        "my_module/security/ir.model.access.csv",
        "my_module/data/initial_data.xml",
        "my_module/static/src/js/field_widget.js",
        "my_module/__init__.py",
        "my_module/__manifest__.py",
        "my_module/hooks.py",
        "my_module/lib/zatca_client.py",
        "my_module/services/einvoice.py",
        "my_module/utils/helpers.py",
        "/opt/odoo/lib/my_module/models/partner.py",
    ]
    for p in runtime_paths:
        res = classify_file(p)
        assert res.scope == Scope.RUNTIME, f"Failed for {p}: got {res.scope}"


def test_classify_test_files():
    test_paths = [
        "my_module/tests/test_partner.py",
        "my_module/tests/common.py",
        "my_module/test_flow.py",
        "my_module/integration_test.py",
    ]
    for p in test_paths:
        res = classify_file(p)
        assert res.scope == Scope.TEST, f"Failed for {p}: got {res.scope}"


def test_classify_demo_files():
    res1 = classify_file("my_module/demo/demo_data.xml")
    assert res1.scope == Scope.DEMO

    # Manifest declared demo file in data folder
    res2 = classify_file(
        "my_module/data/dummy_users.xml",
        manifest_demo_files={"data/dummy_users.xml"},
    )
    assert res2.scope == Scope.DEMO


def test_classify_vendor_files():
    res_lib = classify_file("my_module/static/lib/chartjs/chart.js")
    assert res_lib.scope == Scope.VENDOR

    res_node = classify_file("my_module/node_modules/package/index.js")
    assert res_node.scope == Scope.VENDOR

    res_min = classify_file("my_module/static/src/js/plugin.min.js")
    assert res_min.scope == Scope.VENDOR
    assert not res_min.is_runtime_referenced_vendor


def test_classify_runtime_referenced_vendor():
    # Minified library explicitly loaded in runtime assets
    res = classify_file(
        "my_module/static/lib/select2.min.js",
        runtime_asset_files={"static/lib/select2.min.js"},
    )
    assert res.scope == Scope.VENDOR
    assert res.is_runtime_referenced_vendor is True


def test_classify_description_and_generated():
    res_desc = classify_file("my_module/static/description/icon.png")
    assert res_desc.scope == Scope.DESCRIPTION

    res_pycache = classify_file("my_module/models/__pycache__/partner.cpython-312.pyc")
    assert res_pycache.scope == Scope.GENERATED

    res_cov = classify_file("coverage/report.html")
    assert res_cov.scope == Scope.GENERATED


def test_classify_unknown():
    res = classify_file("my_module/scratchpad.txt")
    assert res.scope == Scope.UNKNOWN
