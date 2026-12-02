from pathlib import Path

from odoo_migrator.rules.engine import RuleEngine
from odoo_migrator.rules.starter_rules import build_starter_evaluator_registry, get_starter_rule_registry
from odoo_migrator.scanners import PythonScanner, XmlScanner
from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import (
    SourceOrigin,
    TargetIndexData,
    TargetIndexMetadata,
    TargetFieldInfo,
    TargetLocation,
    TargetMethodInfo,
    TargetModelInfo,
)


ROOT = Path(__file__).parents[1]


def _engine() -> RuleEngine:
    return RuleEngine(get_starter_rule_registry(), evaluators=build_starter_evaluator_registry())


def test_dictionary_accesses_are_scanned_and_mapped():
    observations = PythonScanner.scan_text(
        """
value = vals['qty_done']
value = vals.get('qty_done')
""",
        "custom_mod",
        "sample.py",
    )
    accesses = [item for item in observations if item.kind == "DICT_ACCESS"]
    assert {(item.data["key"], item.data["access"]) for item in accesses} == {
        ("qty_done", "subscript"),
        ("qty_done", "get"),
    }


def test_declared_optional_provider_is_not_reported_as_missing():
    source = (ROOT / "fixtures/negative/py_optional_provider_field.py").read_text(encoding="utf-8")
    observations = PythonScanner.scan_text(source, "custom_mod", "optional.py")
    findings = _engine().evaluate(
        observations,
        source_version=16,
        target_version=19,
        project_context={"project_dependencies": {"custom_mod": {"point_of_sale"}}},
    )
    assert not any(item.rule_id == "PY19-FIELD-UNKNOWN-COMODEL-001" for item in findings)


def test_ambiguous_legacy_field_is_manual_review():
    source = (ROOT / "fixtures/positive/py_ambiguous_payment.py").read_text(encoding="utf-8")
    findings = _engine().evaluate(PythonScanner.scan_text(source, "custom_mod", "ambiguous.py"), source_version=16, target_version=19)
    matching = [item for item in findings if item.rule_id == "PY19-AMBIGUOUS-RENAMED-FIELD-001"]
    assert len(matching) == 1
    assert matching[0].fix_policy.value == "manual"


def test_stock_safe_mapping_requires_proven_self_model():
    source = (ROOT / "fixtures/positive/py_stock_qty_access.py").read_text(encoding="utf-8")
    findings = _engine().evaluate(PythonScanner.scan_text(source, "custom_mod", "stock.py"), source_version=16, target_version=19)
    assert any(item.rule_id == "PY17-STOCK-MOVE-LINE-QTY-DONE-001" for item in findings)
    unrelated = PythonScanner.scan_text("value = line.qty_done", "custom_mod", "unrelated.py")
    assert not any(item.rule_id == "PY17-STOCK-MOVE-LINE-QTY-DONE-001" for item in _engine().evaluate(unrelated, source_version=16, target_version=19))
    explicit = PythonScanner.scan_text(
        'def read(env):\n    line = env["stock.move.line"].browse(1)\n    return line.qty_done\n',
        "custom_mod",
        "explicit.py",
    )
    assert any(item.data.get("resolved_model") == "stock.move.line" for item in explicit if item.kind == "ATTRIBUTE_ACCESS")
    assert any(item.rule_id == "PY17-STOCK-MOVE-LINE-QTY-DONE-001" for item in _engine().evaluate(explicit, source_version=16, target_version=19))
    mapped = PythonScanner.scan_text(
        'def read(env):\n    lines = env["stock.move.line"].search([])\n    return lines.mapped("qty_done")\n',
        "custom_mod",
        "mapped.py",
    )
    assert any(item.kind == "FIELD_PATH_ACCESS" and item.data.get("resolved_model") == "stock.move.line" for item in mapped)
    assert any(item.rule_id == "PY19-DIRECT-RENAMED-FIELD-001" for item in _engine().evaluate(mapped, source_version=16, target_version=19))


def test_decorator_field_paths_are_scanned_and_remapped():
    source = (ROOT / "fixtures/positive/py_decorator_field_paths.py").read_text(encoding="utf-8")
    observations = PythonScanner.scan_text(source, "custom_mod", "decorators.py")
    functions = [item for item in observations if item.kind == "FUNCTION"]
    assert {item["path"] for fn in functions for item in fn.data.get("decorator_paths", [])} == {
        "qty_done", "reserved_uom_qty"
    }
    findings = _engine().evaluate(observations, source_version=16, target_version=19)
    assert any(item.rule_id == "PY19-API-DEPENDS-RENAMED-PATH-001" for item in findings)


def test_employee_contract_rule_is_model_scoped():
    source = (ROOT / "fixtures/positive/py_employee_contract.py").read_text(encoding="utf-8")
    findings = _engine().evaluate(PythonScanner.scan_text(source, "custom_mod", "employee.py"), source_version=16, target_version=19)
    assert any(item.rule_id == "PY19-EMPLOYEE-CONTRACT-ID-001" for item in findings)
    unrelated = PythonScanner.scan_text(
        'from odoo import models\nclass Custom(models.Model):\n    _name = "x.custom"\n    def read(self):\n        return self.contract_id\n',
        "custom_mod",
        "unrelated_contract.py",
    )
    assert not any(item.rule_id == "PY19-EMPLOYEE-CONTRACT-ID-001" for item in _engine().evaluate(unrelated, source_version=16, target_version=19))


def test_direct_core_field_access_rule_is_model_scoped():
    source = (ROOT / "fixtures/positive/py_direct_renamed_fields.py").read_text(encoding="utf-8")
    findings = _engine().evaluate(PythonScanner.scan_text(source, "custom_mod", "direct.py"), source_version=16, target_version=19)
    matching = [item for item in findings if item.rule_id == "PY19-DIRECT-RENAMED-FIELD-001"]
    assert len(matching) == 2
    custom_tax = PythonScanner.scan_text(
        'from odoo import models\nclass Custom(models.Model):\n    _name = "x.custom"\n    def read(self):\n        return self.tax_id\n',
        "custom_mod",
        "custom_tax.py",
    )
    assert not any(item.rule_id == "PY19-DIRECT-RENAMED-FIELD-001" for item in _engine().evaluate(custom_tax, source_version=16, target_version=19))


def test_direct_core_field_access_rule_covers_xml_views():
    source = (ROOT / "fixtures/positive/xml_direct_renamed_fields.xml").read_text(encoding="utf-8")
    findings = _engine().evaluate(XmlScanner.scan_text(source, "custom_mod", "direct.xml"), source_version=16, target_version=19)
    matching = [item for item in findings if item.rule_id == "PY19-DIRECT-RENAMED-FIELD-001"]
    assert len(matching) == 1


def test_direct_core_field_path_uses_target_comodel_resolution():
    location = TargetLocation(SourceOrigin.COMMUNITY, "stock", "stock/models/stock_move.py", 10)
    data = TargetIndexData(
        models={
            "stock.move": [TargetModelInfo("stock.move", "StockMove", location=location)],
            "stock.move.line": [TargetModelInfo("stock.move.line", "StockMoveLine", location=location)],
        },
        fields={
            "stock.move": {"move_line_ids": [TargetFieldInfo("move_line_ids", "one2many", "stock.move", "StockMove", location, comodel="stock.move.line")]},
            "stock.move.line": {"quantity": [TargetFieldInfo("quantity", "float", "stock.move.line", "StockMoveLine", location)]},
        },
    )
    target_index = TargetSourceIndex(data)
    source = 'value = self.env["stock.move"].move_line_ids.mapped("qty_done")\n'
    findings = _engine().evaluate(
        PythonScanner.scan_text(source, "custom_mod", "nested.py"),
        target_index=target_index,
        source_version=16,
        target_version=19,
    )
    assert any(item.rule_id == "PY19-DIRECT-RENAMED-FIELD-001" for item in findings)


def test_removed_core_field_detects_related_sale_order_access():
    """Detect sale.order.analytic_account_id through sale.order.line.order_id."""
    location = TargetLocation(SourceOrigin.COMMUNITY, "sale", "sale/models/sale_order.py", 10)
    target_index = TargetSourceIndex(TargetIndexData(
        metadata=TargetIndexMetadata(is_complete_target=True, core_models_indexed=True),
        models={
            "sale.order.line": [TargetModelInfo("sale.order.line", "SaleOrderLine", location=location)],
            "sale.order": [TargetModelInfo("sale.order", "SaleOrder", location=location)],
        },
        fields={
            "sale.order.line": {
                "order_id": [TargetFieldInfo("order_id", "many2one", "sale.order.line", "SaleOrderLine", location, comodel="sale.order")],
            },
            "sale.order": {},
        },
    ))
    source = (
        'from odoo import models\n'
        'class SaleLine(models.Model):\n'
        '    _inherit = "sale.order.line"\n'
        '    def _compute_x(self):\n'
        '        if self.order_id.analytic_account_id:\n'
        '            return True\n'
    )
    findings = _engine().evaluate(
        PythonScanner.scan_text(source, "custom_mod", "sales.py"),
        target_index=target_index,
        source_version=16,
        target_version=19,
    )
    matching = [item for item in findings if item.rule_id == "PY19-REMOVED-CORE-FIELD-001"]
    assert matching
    assert matching[0].target_context["model"] == "sale.order"


def test_sql_schema_reference_is_manual_and_detects_dynamic_sql():
    source = (ROOT / "fixtures/positive/py_sql_schema_reference.py").read_text(encoding="utf-8")
    observations = PythonScanner.scan_text(source, "custom_mod", "sql.py")
    sql = [item for item in observations if item.kind == "SQL_EXECUTE"]
    assert len(sql) == 2
    assert sql[0].data["tables"] == ["stock_move_line"]
    findings = _engine().evaluate(observations, source_version=16, target_version=19)
    matching = [item for item in findings if item.rule_id == "PY19-SQL-SCHEMA-REFERENCE-001"]
    assert len(matching) == 2
    assert all(item.fix_policy.value == "manual" for item in matching)


def test_sql_schema_reference_includes_target_field_evidence():
    location = TargetLocation(SourceOrigin.COMMUNITY, "stock", "stock/models/stock_move_line.py", 10)
    data = TargetIndexData(
        models={"stock.move.line": [TargetModelInfo("stock.move.line", "StockMoveLine", location=location)]},
        fields={"stock.move.line": {"quantity": [TargetFieldInfo("quantity", "float", "stock.move.line", "StockMoveLine", location)]}},
    )
    target_index = TargetSourceIndex(data)
    target_index.metadata.is_complete_target = True
    target_index.metadata.community_root = "/target/community"
    target_index.metadata.core_models_indexed = True
    source = "self.env.cr.execute(\"SELECT qty_done FROM stock_move_line\")\n"
    findings = _engine().evaluate(
        PythonScanner.scan_text(source, "custom_mod", "sql.py"),
        target_index=target_index,
        source_version=16,
        target_version=19,
    )
    finding = next(item for item in findings if item.rule_id == "PY19-SQL-SCHEMA-REFERENCE-001")
    assert finding.evidence[1].metadata["target_schema"][0]["replacement_exists"] is True


def test_removed_method_requires_complete_target_coverage():
    location = TargetLocation(SourceOrigin.COMMUNITY, "hr", "hr/models/hr_employee.py", 10)
    data = TargetIndexData(
        models={"hr.employee": [TargetModelInfo("hr.employee", "Employee", location=location)]}
    )
    target_index = TargetSourceIndex(data)
    target_index.metadata.is_complete_target = True
    target_index.metadata.community_root = "/target/community"
    source = (ROOT / "fixtures/positive/py_removed_method.py").read_text(encoding="utf-8")
    findings = _engine().evaluate(PythonScanner.scan_text(source, "custom_mod", "removed.py"), target_index=target_index, source_version=16, target_version=19)
    assert any(item.rule_id == "PY19-METHOD-REMOVED-OR-MOVED-001" for item in findings)


def test_representative_removed_method_fixture_is_scanned():
    location = TargetLocation(SourceOrigin.COMMUNITY, "stock", "stock/models/stock_move.py", 10)
    target_index = TargetSourceIndex(TargetIndexData(models={"stock.move": [TargetModelInfo("stock.move", "StockMove", location=location)]}))
    target_index.metadata.is_complete_target = True
    target_index.metadata.community_root = "/target/community"
    source = (ROOT / "fixtures/positive/py_method_drift_representative.py").read_text(encoding="utf-8")
    findings = _engine().evaluate(PythonScanner.scan_text(source, "custom_mod", "method_drift.py"), target_index=target_index, source_version=16, target_version=19)
    assert len([item for item in findings if item.rule_id == "PY19-METHOD-REMOVED-OR-MOVED-001"]) >= 1


def test_removed_core_field_is_manual_and_model_scoped():
    source = (ROOT / "fixtures/positive/py_removed_core_fields.py").read_text(encoding="utf-8")
    location = TargetLocation(SourceOrigin.COMMUNITY, "stock", "stock/models/stock_move.py", 10)
    target_index = TargetSourceIndex(TargetIndexData(models={"stock.move": [TargetModelInfo("stock.move", "StockMove", location=location)]}))
    target_index.metadata.is_complete_target = True
    target_index.metadata.community_root = "/target/community"
    findings = _engine().evaluate(PythonScanner.scan_text(source, "custom_mod", "removed_field.py"), target_index=target_index, source_version=16, target_version=19)
    matching = [item for item in findings if item.rule_id == "PY19-REMOVED-CORE-FIELD-001"]
    assert len(matching) == 1
    assert matching[0].fix_policy.value == "manual"


def test_removed_semantic_sale_analytic_field_is_manual():
    source = (ROOT / "fixtures/positive/py_removed_semantic_fields.py").read_text(encoding="utf-8")
    location = TargetLocation(SourceOrigin.COMMUNITY, "sale", "sale/models/sale_order.py", 10)
    target_index = TargetSourceIndex(TargetIndexData(models={"sale.order": [TargetModelInfo("sale.order", "SaleOrder", location=location)]}))
    target_index.metadata.is_complete_target = True
    target_index.metadata.community_root = "/target/community"
    findings = _engine().evaluate(PythonScanner.scan_text(source, "custom_mod", "semantic.py"), target_index=target_index, source_version=16, target_version=19)
    matching = [item for item in findings if item.rule_id == "PY19-REMOVED-CORE-FIELD-001"]
    assert len(matching) == 1
    assert matching[0].fix_policy.value == "manual"


def test_xml_missing_field_uses_complete_target_index():
    location = TargetLocation(SourceOrigin.COMMUNITY, "base", "base/models/res_partner.py", 10)
    data = TargetIndexData(
        models={"res.partner": [TargetModelInfo("res.partner", "ResPartner", location=location)]},
        fields={"res.partner": {}},
    )
    target_index = TargetSourceIndex(data)
    target_index.metadata.is_complete_target = True
    target_index.metadata.community_root = "/target/community"
    source = (ROOT / "fixtures/positive/xml_missing_target_field.xml").read_text(encoding="utf-8")
    findings = _engine().evaluate(
        XmlScanner.scan_text(source, "custom_mod", "missing.xml"),
        target_index=target_index,
        source_version=16,
        target_version=19,
        project_context={"project_fields": {}},
    )
    assert any(item.rule_id == "XML19-VIEW-FIELD-MISSING-001" for item in findings)


def test_xml_missing_data_field_uses_record_model():
    location = TargetLocation(SourceOrigin.COMMUNITY, "base", "base/models/res_partner.py", 10)
    data = TargetIndexData(
        models={"res.partner": [TargetModelInfo("res.partner", "ResPartner", location=location)]},
        fields={"res.partner": {}},
    )
    target_index = TargetSourceIndex(data)
    target_index.metadata.is_complete_target = True
    target_index.metadata.community_root = "/target/community"
    target_index.metadata.core_models_indexed = True
    source = (ROOT / "fixtures/positive/xml_missing_data_field.xml").read_text(encoding="utf-8")
    findings = _engine().evaluate(
        XmlScanner.scan_text(source, "custom_mod", "missing_data.xml"),
        target_index=target_index,
        source_version=16,
        target_version=19,
        project_context={"project_fields": {}},
    )
    assert any(item.rule_id == "XML19-VIEW-FIELD-MISSING-001" for item in findings)


def test_xml_missing_data_field_skips_partial_core_index():
    location = TargetLocation(SourceOrigin.COMMUNITY, "base", "base/models/res_partner.py", 10)
    data = TargetIndexData(
        models={"res.partner": [TargetModelInfo("res.partner", "ResPartner", location=location)]},
        fields={"res.partner": {}},
    )
    target_index = TargetSourceIndex(data)
    target_index.metadata.is_complete_target = True
    target_index.metadata.community_root = "/target/community"
    source = (ROOT / "fixtures/positive/xml_missing_data_field.xml").read_text(encoding="utf-8")
    findings = _engine().evaluate(
        XmlScanner.scan_text(source, "custom_mod", "missing_data.xml"),
        target_index=target_index,
        source_version=16,
        target_version=19,
        project_context={"project_fields": {}},
    )
    assert not any(item.rule_id == "XML19-VIEW-FIELD-MISSING-001" for item in findings)


def test_method_signature_drift_compares_target_signature():
    location = TargetLocation(SourceOrigin.COMMUNITY, "stock", "stock/models/stock_move.py", 10)
    data = TargetIndexData(
        models={"stock.move": [TargetModelInfo("stock.move", "StockMove", location=location)]},
        methods={
            "stock.move": {
                "_action_done": [
                    TargetMethodInfo("_action_done", "stock.move", "StockMove", location, parameters=["self"])
                ]
            }
        },
    )
    target_index = TargetSourceIndex(data)
    source = (ROOT / "fixtures/positive/py_method_signature_drift.py").read_text(encoding="utf-8")
    findings = _engine().evaluate(
        PythonScanner.scan_text(source, "custom_mod", "method.py"),
        target_index=target_index,
        source_version=16,
        target_version=19,
    )
    assert any(item.rule_id == "PY19-METHOD-OVERRIDE-SIGNATURE-001" for item in findings)


def test_xml_removed_group_fields_are_model_scoped():
    source = (ROOT / "fixtures/positive/xml_removed_group_fields.xml").read_text(encoding="utf-8")
    findings = _engine().evaluate(XmlScanner.scan_text(source, "custom_mod", "groups.xml"), source_version=16, target_version=19)
    matching = [item for item in findings if item.rule_id == "XML19-REMOVED-GROUP-FIELDS-001"]
    assert {item.start_line for item in matching} == {8}
    category = next(item for item in matching if item.start_line == 8)
    assert category.target_context.get("old_category_xmlid") == "base.module_category_sales_management"
    groups_id_matching = [item for item in findings if item.rule_id == "XML19-FIELD-GROUPS-ID-001"]
    assert {item.start_line for item in groups_id_matching} == {4}
