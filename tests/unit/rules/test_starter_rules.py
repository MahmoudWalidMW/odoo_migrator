"""Tests for Phase 4 starter migration rules, fixtures, version transitions, and evidence contracts."""

from pathlib import Path
import pytest

from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.rules.engine import RuleEngine
from odoo_migrator.rules.evaluation import EvaluationState
from odoo_migrator.rules.packs import KNOWN_PACKS, compose_packs
from odoo_migrator.rules.registry import EvidenceRequirement, RuleLifecycle
from odoo_migrator.rules.starter_rules import (
    STARTER_RULES,
    build_starter_evaluator_registry,
    get_starter_rule_registry,
)
from odoo_migrator.scanners import JavaScriptScanner, ManifestScanner, PythonScanner, XmlScanner
from odoo_migrator.scanners.models import Observation, ResolutionCertainty, SourceSpan
from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import (
    IndexCoverage,
    SourceOrigin,
    TargetIndexData,
    TargetLocation,
    TargetModuleInfo,
)

FIXTURES_DIR = Path(__file__).parents[2] / "fixtures"


@pytest.fixture
def starter_registry():
    return get_starter_rule_registry()


@pytest.fixture
def starter_evaluators():
    return build_starter_evaluator_registry()


@pytest.fixture
def rule_engine(starter_registry, starter_evaluators):
    return RuleEngine(starter_registry, evaluators=starter_evaluators)


@pytest.fixture
def complete_target_index():
    """Build a complete TargetSourceIndex fixture containing standard modules (base, web)."""
    loc = TargetLocation(SourceOrigin.COMMUNITY, "base", "base/__manifest__.py", 1)
    modules = {
        "base": TargetModuleInfo("base", SourceOrigin.COMMUNITY, "base/__manifest__.py"),
        "web": TargetModuleInfo("web", SourceOrigin.COMMUNITY, "web/__manifest__.py"),
    }
    data = TargetIndexData(modules=modules)
    index = TargetSourceIndex(data)
    index.metadata.is_complete_target = True
    return index


@pytest.fixture
def incomplete_target_index():
    """Build an incomplete TargetSourceIndex (missing Enterprise or partial scan)."""
    modules = {
        "base": TargetModuleInfo("base", SourceOrigin.COMMUNITY, "base/__manifest__.py"),
    }
    data = TargetIndexData(modules=modules)
    index = TargetSourceIndex(data)
    index.metadata.is_complete_target = False
    return index


# ---------------------------------------------------------------------------
# Registry and Metadata Integrity Tests
# ---------------------------------------------------------------------------

def test_starter_rules_count_and_promotion(starter_registry):
    assert len(STARTER_RULES) == 138
    active_16_19 = starter_registry.active(16, 19)
    assert len(active_16_19) == 137
    for rule in STARTER_RULES:
        assert rule.rule_id
        assert rule.positive_fixtures
        assert rule.negative_fixtures
        for pos_fix in rule.positive_fixtures:
            assert Path(pos_fix).exists(), f"Missing positive fixture file: {pos_fix}"
        for neg_fix in rule.negative_fixtures:
            assert Path(neg_fix).exists(), f"Missing negative fixture file: {neg_fix}"


def test_rule_meta_invariants(starter_registry, starter_evaluators):
    """Verify all promoted rules satisfy meta-invariants required by specification."""
    seen_ids = set()
    for rule in starter_registry.all_rules():
        assert rule.rule_id not in seen_ids, f"Duplicate rule ID: {rule.rule_id}"
        seen_ids.add(rule.rule_id)

        assert not rule.rule_id.startswith("TEST-"), f"Test prefix in production rule: {rule.rule_id}"
        assert rule.lifecycle is RuleLifecycle.PROMOTED

        # Pack validity
        for pack in rule.packs:
            assert pack in KNOWN_PACKS, f"Rule {rule.rule_id} references unknown pack {pack}"

        # Version bounds
        assert 14 <= rule.from_min <= rule.from_max <= 19
        assert 17 <= rule.to_min <= rule.to_max <= 19
        assert rule.from_min <= rule.to_min

        # Evaluator validity
        assert starter_evaluators.get(rule.evaluator_id) is not None

        # Evidence requirements
        assert len(rule.evidence_requirements) > 0
        assert EvidenceRequirement.SOURCE_OBSERVATION in rule.evidence_requirements

        # Policy and risk
        assert isinstance(rule.fix_policy, FixPolicy)
        assert isinstance(rule.fix_risk, FixRisk)


def test_version_transition_and_pack_filtering(starter_registry):
    # All transitions targeting 19 activate all 126 cumulative v19-applicable rules (excluding 17-only JS17-MISSING-ODOO-MODULE-001)
    for src in (14, 15, 16, 17, 18):
        active_to_19 = starter_registry.active(src, 19)
        active_ids_to_19 = {r.rule_id for r in active_to_19}
        assert len(active_to_19) == 137
        assert "JS17-MISSING-ODOO-MODULE-001" not in active_ids_to_19
        assert "XML17-VIEW-ATTRS-001" in active_ids_to_19
        assert "XML18-VIEW-TREE-LIST-001" in active_ids_to_19
        assert "PY19-HTTP-ROUTE-JSON-001" in active_ids_to_19
        assert "MAN19-DEP-MISSING-001" in active_ids_to_19

    # Transitions targeting 18 include <=18 rules and exclude 19-only rules
    for src in (14, 15, 16, 17):
        active_to_18 = {r.rule_id for r in starter_registry.active(src, 18)}
        assert "XML17-VIEW-ATTRS-001" in active_to_18
        assert "XML18-VIEW-TREE-LIST-001" in active_to_18
        assert "MAN19-VERSION-PREFIX-001" in active_to_18
        assert "PY19-HTTP-ROUTE-JSON-001" not in active_to_18
        assert "XML19-SEARCH-GROUP-001" not in active_to_18

    # Transitions targeting 17 include <=17 rules and exclude 18+ and 19+ rules
    for src in (14, 15, 16):
        active_to_17 = {r.rule_id for r in starter_registry.active(src, 17)}
        assert "XML17-VIEW-ATTRS-001" in active_to_17
        assert "MAN19-VERSION-PREFIX-001" in active_to_17
        assert "XML18-VIEW-TREE-LIST-001" not in active_to_17
        assert "PY19-HTTP-ROUTE-JSON-001" not in active_to_17

    # Transition 19 -> 19 only has target_19 hygiene rules active
    active_19_19 = starter_registry.active(19, 19)
    assert len(active_19_19) == 1


# ---------------------------------------------------------------------------
# Python Rule Positive Fixture Tests
# ---------------------------------------------------------------------------

def test_positive_py_api_one(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "py_api_one.py"
    obs = PythonScanner.scan_file(fixture_path, "custom_mod", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "PY16-DECO-API-ONE-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.BLOCKER
    assert matching[0].confidence == Confidence.CONFIRMED


def test_positive_py_api_multi(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "py_api_multi.py"
    obs = PythonScanner.scan_file(fixture_path, "custom_mod", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "PY16-DECO-API-MULTI-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.BLOCKER
    assert matching[0].confidence == Confidence.CONFIRMED


def test_positive_py_route_json(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "py_route_json.py"
    obs = PythonScanner.scan_file(fixture_path, "custom_mod", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "PY19-HTTP-ROUTE-JSON-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.DEPRECATION
    assert matching[0].confidence == Confidence.HIGH


def test_positive_py_osv_import(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "py_osv_import.py"
    obs = PythonScanner.scan_file(fixture_path, "custom_mod", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "PY19-IMPORT-OSV-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.DEPRECATION
    assert matching[0].confidence == Confidence.HIGH


def test_positive_py_field_select(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "py_field_select.py"
    obs = PythonScanner.scan_file(fixture_path, "custom_mod", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "PY16-FIELD-PARAM-SELECT-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.COMPATIBILITY
    assert matching[0].confidence == Confidence.CONFIRMED


# ---------------------------------------------------------------------------
# XML Rule Positive Fixture Tests
# ---------------------------------------------------------------------------

def test_positive_xml_tree_view(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "xml_tree_view.xml"
    content = fixture_path.read_text()
    obs = XmlScanner.scan_text(content, "custom_mod", "views/partner.xml", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "XML18-VIEW-TREE-LIST-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.COMPATIBILITY
    assert matching[0].confidence == Confidence.CONFIRMED


def test_positive_xml_legacy_attrs_field(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "xml_legacy_attrs.xml"
    content = fixture_path.read_text()
    obs = XmlScanner.scan_text(content, "custom_mod", "views/partner.xml", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "XML17-VIEW-ATTRS-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.COMPATIBILITY
    assert matching[0].confidence == Confidence.HIGH
    assert matching[0].fix_policy == FixPolicy.SAFE_AUTO
    assert matching[0].fix_risk == FixRisk.MECHANICAL


def test_xml_legacy_attrs_malformed_domain_policy_manual(rule_engine):
    xml_content = """<odoo>
        <record id="v1" model="ir.ui.view">
            <field name="arch" type="xml">
                <form>
                    <field name="foo" attrs="{'invisible': [('is_boolean', '=', False), '|', '|', ('state', '!=', 'open'), ('type', 'in', ('a', 'b'))]}"/>
                </form>
            </field>
        </record>
    </odoo>"""
    obs = XmlScanner.scan_text(xml_content, "custom_mod", "views/test.xml", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)
    matching = [f for f in findings if f.rule_id == "XML17-VIEW-ATTRS-001"]
    assert len(matching) == 1
    assert matching[0].fix_policy == FixPolicy.MANUAL
    assert matching[0].fix_risk == FixRisk.SEMANTIC


def test_positive_xml_legacy_attrs_button(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "xml_legacy_attrs_button.xml"
    content = fixture_path.read_text()
    obs = XmlScanner.scan_text(content, "custom_mod", "views/partner.xml", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "XML17-VIEW-ATTRS-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.COMPATIBILITY
    assert matching[0].confidence == Confidence.HIGH
    assert matching[0].fix_policy == FixPolicy.SAFE_AUTO
    assert matching[0].fix_risk == FixRisk.MECHANICAL


def test_positive_xml_legacy_states_field(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "xml_legacy_states.xml"
    content = fixture_path.read_text()
    obs = XmlScanner.scan_text(content, "custom_mod", "views/partner.xml", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "XML17-VIEW-STATES-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.COMPATIBILITY
    assert matching[0].confidence == Confidence.HIGH


def test_positive_xml_legacy_states_button(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "xml_legacy_states_button.xml"
    content = fixture_path.read_text()
    obs = XmlScanner.scan_text(content, "custom_mod", "views/partner.xml", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "XML17-VIEW-STATES-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.COMPATIBILITY
    assert matching[0].confidence == Confidence.HIGH


# ---------------------------------------------------------------------------
# Manifest Rule Positive Fixture Tests
# ---------------------------------------------------------------------------

def test_positive_manifest_missing_dependency(rule_engine, complete_target_index):
    fixture_path = FIXTURES_DIR / "positive" / "manifest_missing_dep.py"
    data = eval(fixture_path.read_text())
    obs = ManifestScanner.scan(data, "custom_mod", "__manifest__.py", "runtime")
    findings = rule_engine.evaluate(obs, complete_target_index, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "MAN19-DEP-MISSING-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.BLOCKER
    assert matching[0].confidence == Confidence.CONFIRMED
    assert len(matching[0].evidence) == 2  # source evidence + target evidence


def test_positive_manifest_multi_missing_dependencies(rule_engine, complete_target_index):
    """Manifest with multiple missing dependencies produces distinct findings with no collisions."""
    fixture_path = FIXTURES_DIR / "positive" / "manifest_multi_missing_dep.py"
    data = eval(fixture_path.read_text())
    obs = ManifestScanner.scan(data, "custom_mod", "__manifest__.py", "runtime")
    findings = rule_engine.evaluate(obs, complete_target_index, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "MAN19-DEP-MISSING-001"]
    # There are 2 missing dependencies in this fixture: non_existent_addon_alpha and non_existent_addon_beta
    assert len(matching) == 2

    # Assert distinct fingerprints and unique item metadata
    fingerprints = {f.fingerprint for f in matching}
    assert len(fingerprints) == 2

    dep_keys = {f.metadata.get("item") for f in matching}
    assert dep_keys == {"missing_dep_alpha", "missing_dep_beta"}

    for finding in matching:
        assert finding.impact == Impact.BLOCKER
        assert finding.confidence == Confidence.CONFIRMED
        assert len(finding.evidence) == 2


def test_positive_manifest_old_version(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "manifest_old_version.py"
    data = eval(fixture_path.read_text())
    obs = ManifestScanner.scan(data, "custom_mod", "__manifest__.py", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "MAN19-VERSION-PREFIX-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.COMPATIBILITY
    assert matching[0].confidence == Confidence.HIGH


# ---------------------------------------------------------------------------
# JavaScript Rule Positive Fixture Tests
# ---------------------------------------------------------------------------

def test_positive_js_odoo_define(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "js_odoo_define.js"
    content = fixture_path.read_text()
    obs = JavaScriptScanner.scan_text(content, "custom_mod", "static/src/js/widget.js", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "JS17-LEGACY-DEFINE-001"]
    assert len(matching) == 1
    assert matching[0].impact == Impact.BEHAVIOR
    assert matching[0].confidence == Confidence.HIGH


def test_positive_js_require(rule_engine):
    fixture_path = FIXTURES_DIR / "positive" / "js_require.js"
    content = fixture_path.read_text()
    obs = JavaScriptScanner.scan_text(content, "custom_mod", "static/src/js/service.js", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)

    matching = [f for f in findings if f.rule_id == "JS17-LEGACY-REQUIRE-001"]
    assert len(matching) == 2  # two require() calls in js_require.js
    assert matching[0].impact == Impact.BEHAVIOR
    assert matching[0].confidence == Confidence.HIGH


# ---------------------------------------------------------------------------
# Negative Fixture Tests (Zero False Positives)
# ---------------------------------------------------------------------------

def test_negative_py_fixtures(rule_engine):
    neg_files = [
        "py_api_model.py",
        "py_api_one_comment.py",
        "py_api_multi_comment.py",
        "py_route_http.py",
        "py_route_jsonrpc.py",
        "py_normal_import.py",
        "py_osv_in_string.py",
        "py_field_index.py",
        "py_dynamic_call.py",
    ]
    for filename in neg_files:
        fixture_path = FIXTURES_DIR / "negative" / filename
        obs = PythonScanner.scan_file(fixture_path, "custom_mod", "runtime")
        findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)
        assert len(findings) == 0, f"Negative fixture '{filename}' produced false positives: {findings}"


def test_call_observation_with_none_callee_does_not_crash(rule_engine):
    """Ensure dynamic calls (callee=None) do not cause AttributeError in rule evaluation."""
    obs = [
        Observation(
            "CALL",
            "custom_mod",
            "models/test.py",
            "runtime",
            {"callee": None, "arguments": [None], "keywords": {}},
            SourceSpan(1),
            {},
            ResolutionCertainty.KNOWN,
            "python_ast",
        )
    ]
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)
    assert len(findings) == 0


def test_from_import_with_none_module_does_not_crash(rule_engine):
    """Ensure relative imports (module=None) do not cause AttributeError in rule evaluation."""
    obs = [
        Observation(
            "FROM_IMPORT",
            "custom_mod",
            "models/test.py",
            "runtime",
            {"module": None, "name": "sibling", "asname": None, "level": 1},
            SourceSpan(1),
            {},
            ResolutionCertainty.KNOWN,
            "python_ast",
        )
    ]
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)
    assert len(findings) == 0


def test_negative_xml_fixtures(rule_engine):
    neg_files = [
        "xml_list_view.xml",
        "xml_qweb_tree_literal.xml",
        "xml_no_attrs.xml",
        "xml_inline_invisible.xml",
        "xml_no_states.xml",
        "xml_invisible_domain.xml",
        "xml_button_invisible.xml",
    ]
    for filename in neg_files:
        fixture_path = FIXTURES_DIR / "negative" / filename
        obs = XmlScanner.scan_text(fixture_path.read_text(), "custom_mod", "views/view.xml", "runtime")
        findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)
        assert len(findings) == 0, f"Negative XML fixture '{filename}' produced false positives: {findings}"


def test_negative_manifest_fixtures(rule_engine, complete_target_index):
    for filename in ("manifest_valid_dep.py", "manifest_base_dep.py", "manifest_valid_version.py"):
        fixture_path = FIXTURES_DIR / "negative" / filename
        data = eval(fixture_path.read_text())
        obs = ManifestScanner.scan(data, "custom_mod", "__manifest__.py", "runtime")
        findings = rule_engine.evaluate(obs, complete_target_index, source_version=16, target_version=19)
        assert len(findings) == 0, f"Valid manifest '{filename}' produced false findings: {findings}"


def test_negative_js_fixtures(rule_engine):
    for filename in ("js_es_module.js", "js_es_import.js"):
        fixture_path = FIXTURES_DIR / "negative" / filename
        obs = JavaScriptScanner.scan_text(fixture_path.read_text(), "custom_mod", "static/src/js/file.js", "runtime")
        findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)
        assert len(findings) == 0, f"Negative JS fixture '{filename}' produced false positives: {findings}"


# ---------------------------------------------------------------------------
# Ambiguous Fixture & Scope Policy Tests
# ---------------------------------------------------------------------------

def test_ambiguous_manifest_incomplete_target_index(rule_engine, incomplete_target_index):
    """Incomplete target index must not produce confirmed blocker findings (DEC-007)."""
    fixture_path = FIXTURES_DIR / "ambiguous" / "manifest_incomplete_target.py"
    data = eval(fixture_path.read_text())
    obs = ManifestScanner.scan(data, "custom_mod", "__manifest__.py", "runtime")
    findings = rule_engine.evaluate(obs, incomplete_target_index, source_version=16, target_version=19)
    # With incomplete target index, MAN19-DEP-MISSING-001 must NOT produce a confirmed finding
    matching = [f for f in findings if f.rule_id == "MAN19-DEP-MISSING-001"]
    assert len(matching) == 0


def test_scope_policy_on_vendor_and_unknown(rule_engine):
    """Vendor/description scopes calibrate to cosmetic; unknown scope never becomes runtime blocker."""
    # Vendor JS fixture
    vendor_fixture = FIXTURES_DIR / "negative" / "js_odoo_define_vendor.js"
    obs_vendor = JavaScriptScanner.scan_text(vendor_fixture.read_text(), "custom_mod", "static/lib/vendor.js", "vendor")
    findings_vendor = rule_engine.evaluate(obs_vendor, None, source_version=16, target_version=19)

    matching_vendor = [f for f in findings_vendor if f.rule_id == "JS17-LEGACY-DEFINE-001"]
    assert len(matching_vendor) == 1
    # ScopePolicy calibrates vendor impact from BEHAVIOR -> COSMETIC
    assert matching_vendor[0].impact == Impact.COSMETIC
    assert matching_vendor[0].scope == Scope.VENDOR

    # Unknown scope Python fixture
    pos_py = FIXTURES_DIR / "positive" / "py_api_one.py"
    obs_unknown = PythonScanner.scan_file(pos_py, "custom_mod", "unknown")
    findings_unknown = rule_engine.evaluate(obs_unknown, None, source_version=16, target_version=19)

    matching_unknown = [f for f in findings_unknown if f.rule_id == "PY16-DECO-API-ONE-001"]
    assert len(matching_unknown) == 1
    # ScopePolicy calibrates BLOCKER -> COMPATIBILITY, and CONFIRMED -> LOW
    assert matching_unknown[0].impact == Impact.COMPATIBILITY
    assert matching_unknown[0].confidence == Confidence.LOW
    assert matching_unknown[0].scope == Scope.UNKNOWN


def test_python_field_states_remains_detected_as_manual(rule_engine):
    content = (FIXTURES_DIR / "positive" / "py_field_states.py").read_text()
    observations = PythonScanner.scan_text(content, "custom_mod", "models/partner.py", "runtime")
    findings = rule_engine.evaluate(observations, None, source_version=16, target_version=19)
    matching = [f for f in findings if f.rule_id == "PY17-FIELD-PARAM-STATES-001"]
    assert matching
    for finding in matching:
        assert finding.fix_policy is FixPolicy.MANUAL
        assert finding.fix_risk is FixRisk.SEMANTIC


def test_py19_create_model_multi_and_ir_sequence_get(rule_engine):
    from odoo_migrator.fixers.engine import FixEngine

    code = (
        "from odoo import api, models\n\n"
        "class HrLoan(models.Model):\n"
        "    _name = 'hr.loan'\n\n"
        "    @api.model\n"
        "    def create(self, values):\n"
        "        values['name'] = self.env['ir.sequence'].get('hr.loan.seq') or ' '\n"
        "        res = super(HrLoan, self).create(values)\n"
        "        return res\n"
    )
    obs = PythonScanner.scan_text(code, "custom_mod", "models/hr_loan.py", "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)
    rids = {f.rule_id for f in findings}
    assert "PY19-CREATE-MODEL-MULTI-001" in rids
    assert "PY19-IR-SEQUENCE-GET-001" in rids

    fix_engine = FixEngine()
    current = code
    for f in findings:
        res, plan = fix_engine.propose(f, original_content=current)
        if plan is not None:
            current = plan.apply_in_memory(current)

    assert "@api.model_create_multi" in current
    assert "def create(self, vals_list):" in current
    assert "for values in vals_list:" in current
    assert "next_by_code('hr.loan.seq')" in current
    assert "return super().create(vals_list)" in current


def test_xml_embedded_subview_does_not_inherit_parent_view_model_renames(rule_engine):
    xml_code = (
        "<odoo>\n"
        "    <record id='inherit_hr_payslip_form' model='ir.ui.view'>\n"
        "        <field name='name'>inherit.hr.payslip.form</field>\n"
        "        <field name='model'>hr.payslip</field>\n"
        "        <field name='arch' type='xml'>\n"
        "            <form>\n"
        "                <field name='allowance_ids'>\n"
        "                    <list>\n"
        "                        <field name='contract_id'/>\n"
        "                    </list>\n"
        "                </field>\n"
        "            </form>\n"
        "        </field>\n"
        "    </record>\n"
        "</odoo>\n"
    )
    obs = XmlScanner.scan_text(xml_code, "custom_mod", "views/hr_payslip.xml", "runtime")
    findings = rule_engine.evaluate(
        obs,
        None,
        source_version=16,
        target_version=19,
        project_context={"project_field_comodels": {("hr.payslip", "allowance_ids"): "allowance.allowance"}},
    )
    rename_findings = [f for f in findings if f.rule_id == "XML19-VIEW-FIELD-RENAME-001"]
    assert len(rename_findings) == 0


def test_complex_create_model_multi_evaluates_to_manual_semantic_and_blocks_autofix(rule_engine, tmp_path):
    """Complex legacy create(self, vals) must emit MANUAL/SEMANTIC finding instead of crashing."""
    from odoo_migrator.domain.enums import FixPolicy, FixRisk
    from odoo_migrator.fixers.engine import FixEngine
    from odoo_migrator.fixers.models import FixStatus

    code = (
        "from odoo import api, models\n"
        "class ComplexLoan(models.Model):\n"
        "    _name = 'hr.loan'\n"
        "    @api.model\n"
        "    def create(self, vals):\n"
        "        if vals.get('fast'):\n"
        "            return super().create(vals)\n"
        "        res = super().create(vals)\n"
        "        res.action_post()\n"
        "        return res\n"
    )
    py_file = tmp_path / "models.py"
    py_file.write_text(code, encoding="utf-8")
    obs = PythonScanner.scan_text(code, "custom_mod", str(py_file), "runtime")
    findings = rule_engine.evaluate(obs, None, source_version=16, target_version=19)
    create_findings = [f for f in findings if f.rule_id == "PY19-CREATE-MODEL-MULTI-001"]
    assert len(create_findings) == 1
    finding = create_findings[0]
    assert finding.fix_policy is FixPolicy.MANUAL
    assert finding.fix_risk is FixRisk.SEMANTIC

    fix_engine = FixEngine()
    res, plan = fix_engine.propose(finding, original_content=code)
    assert plan is None
    assert res.status is FixStatus.SKIPPED_UNSAFE


def test_rule_engine_evaluator_exception_fails_closed(tmp_path):
    """Unexpected evaluator exceptions must raise RuleEvaluationError and abort scan/fix."""
    from odoo_migrator.rules.engine import RuleEngine, RuleEvaluationError
    from odoo_migrator.rules.starter_rules import get_starter_rule_registry

    code = "from odoo import models\nclass M(models.Model):\n    _name = 'm.test'\n"
    obs = PythonScanner.scan_text(code, "custom_mod", str(tmp_path / "m.py"), "runtime")

    registry = get_starter_rule_registry()
    bad_evaluators = {r.evaluator_id: (lambda *a, **kw: 1 / 0) for r in registry.active(16, 19)}
    engine = RuleEngine(registry=registry, evaluators=bad_evaluators)

    with pytest.raises(RuleEvaluationError):
        engine.evaluate(obs, None, source_version=16, target_version=19)


