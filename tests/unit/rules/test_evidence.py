"""Tests for TargetSourceIndex-backed evidence resolvers.

Crucially verifies:
- UNKNOWN != ABSENT
- Unresolved inheritance never becomes confirmed absence
- Target evidence only where the target index can prove it
- Partial index + missing model -> UNKNOWN, not ABSENT_CERTAIN
- Module exists + XML syntax diagnostic + missing XMLID -> UNKNOWN
- Complete target coverage + missing model -> ABSENT_CERTAIN
- Complete target coverage + Python syntax error -> UNKNOWN
- Existing model/field/method/XMLID -> presence still SATISFIED
"""

import pytest

from odoo_migrator.rules.evaluation import (
    EvidenceState,
    extract_field_identity,
    extract_method_identity,
    extract_model_identity,
    extract_parent_xmlid_identity,
    extract_xmlid_identity,
    resolve_direct_parent_view_available,
    resolve_source_observation,
    resolve_target_field_absent_certain,
    resolve_target_field_present,
    resolve_target_method_absent_certain,
    resolve_target_method_present,
    resolve_target_model_absent_certain,
    resolve_target_model_present,
    resolve_target_xmlid_absent_certain,
    resolve_target_xmlid_present,
)
from odoo_migrator.scanners.models import Observation
from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import (
    IndexCoverage,
    InheritanceCertainty,
    SourceOrigin,
    TargetFieldInfo,
    TargetIndexData,
    TargetIndexMetadata,
    TargetLocation,
    TargetMethodInfo,
    TargetModelInfo,
    TargetModuleInfo,
    TargetViewInfo,
    TargetXmlIdInfo,
)


class DummyRule:
    observation_kinds = ("CALL_METHOD", "FIELD_DEF", "XML_RECORD", "XPATH")


def _build_test_index(
    is_complete_target: bool = False,
    diagnostics: list[dict] | None = None,
) -> TargetSourceIndex:
    loc = TargetLocation(SourceOrigin.COMMUNITY, "sale", "models/sale.py", 10)
    canonical_modules = {
        "sale": TargetModuleInfo("sale", SourceOrigin.COMMUNITY, "sale/__manifest__.py"),
    }
    all_providers = {
        "sale": [TargetModuleInfo("sale", SourceOrigin.COMMUNITY, "sale/__manifest__.py")],
    }
    # Model 1: Fully resolved parentage
    model_resolved = TargetModelInfo(
        name="sale.order",
        class_name="SaleOrder",
        inherits_raw=[],
        delegates={},
        location=loc,
    )
    # Model 2: Incomplete parentage (contains <unknown> parent)
    model_incomplete = TargetModelInfo(
        name="custom.order",
        class_name="CustomOrder",
        inherits_raw=["<unknown>"],
        delegates={},
        location=loc,
    )

    models = {
        "sale.order": [model_resolved],
        "custom.order": [model_incomplete],
    }
    fields = {
        "sale.order": {
            "partner_id": [
                TargetFieldInfo("partner_id", "Many2one", "sale.order", "SaleOrder", loc)
            ],
        },
        "custom.order": {},
    }
    methods = {
        "sale.order": {
            "action_confirm": [
                TargetMethodInfo("action_confirm", "sale.order", "SaleOrder", loc, parameters=["self"])
            ],
        },
        "custom.order": {},
    }
    xmlids = {
        "sale.view_order_form": TargetXmlIdInfo(
            "sale.view_order_form", "sale", "view_order_form", "ir.ui.view", loc, is_view=True
        ),
    }
    views = {
        "sale.view_order_form": TargetViewInfo(
            "sale.view_order_form", "sale.order.form", "sale.order", loc, arch="<form><sheet/></form>"
        ),
    }
    metadata = TargetIndexMetadata(
        schema_version=1,
        target_version=19,
        is_complete_target=is_complete_target,
    )
    data = TargetIndexData(
        metadata=metadata,
        modules=canonical_modules,
        all_module_providers=all_providers,
        models=models,
        fields=fields,
        methods=methods,
        xmlids=xmlids,
        views=views,
        diagnostics=diagnostics or [],
    )
    return TargetSourceIndex(data)


def test_source_observation_resolution():
    rule = DummyRule()
    matched_obs = Observation("CALL_METHOD", "x", "a.py", "runtime")
    unmatched_obs = Observation("OTHER_KIND", "x", "a.py", "runtime")

    res1 = resolve_source_observation(rule, matched_obs, None, {})
    assert res1.state is EvidenceState.SATISFIED

    res2 = resolve_source_observation(rule, unmatched_obs, None, {})
    assert res2.state is EvidenceState.UNSATISFIED


def test_existing_items_presence_always_satisfied():
    """Existing model/field/method/XMLID -> presence still SATISFIED."""
    index = _build_test_index(is_complete_target=False)
    rule = DummyRule()

    # Existing model
    obs_m = Observation("CALL_METHOD", "x", "a.py", "runtime", data={"model": "sale.order"})
    res_m = resolve_target_model_present(rule, obs_m, index, {})
    assert res_m.state is EvidenceState.SATISFIED
    assert res_m.target_context["model"] == "sale.order"

    # Existing field
    obs_f = Observation("FIELD_DEF", "x", "a.py", "runtime", data={"model": "sale.order", "field": "partner_id"})
    res_f = resolve_target_field_present(rule, obs_f, index, {})
    assert res_f.state is EvidenceState.SATISFIED
    assert res_f.target_context["field"] == "partner_id"

    # Existing method
    obs_meth = Observation("CALL_METHOD", "x", "a.py", "runtime", data={"model": "sale.order", "method": "action_confirm"})
    res_meth = resolve_target_method_present(rule, obs_meth, index, {})
    assert res_meth.state is EvidenceState.SATISFIED
    assert res_meth.target_context["method"] == "action_confirm"

    # Existing XMLID
    obs_x = Observation("XML_RECORD", "x", "a.xml", "runtime", data={"xmlid": "sale.view_order_form"})
    res_x = resolve_target_xmlid_present(rule, obs_x, index, {})
    assert res_x.state is EvidenceState.SATISFIED
    assert res_x.target_context["xmlid"] == "sale.view_order_form"

    # Existing direct parent view
    obs_v = Observation("XPATH", "x", "a.xml", "runtime", data={"inherit_id": "sale.view_order_form"})
    res_v = resolve_direct_parent_view_available(rule, obs_v, index, {})
    assert res_v.state is EvidenceState.SATISFIED
    assert "<form" in res_v.target_context["parent_arch"]


def test_partial_target_index_missing_model_must_be_unknown():
    """partial target index + missing model -> UNKNOWN, not ABSENT_CERTAIN."""
    partial_index = _build_test_index(is_complete_target=False)
    rule = DummyRule()

    obs = Observation("CALL_METHOD", "x", "a.py", "runtime", data={"model": "non.existent.model"})
    res = resolve_target_model_absent_certain(rule, obs, partial_index, {})

    # MUST be UNKNOWN because partial index cannot prove absence!
    assert res.state is EvidenceState.UNKNOWN
    assert "incomplete" in res.reason.lower()


def test_complete_target_coverage_missing_model_is_absent_certain():
    """complete target coverage + missing target -> ABSENT_CERTAIN only if completeness established."""
    complete_index = _build_test_index(is_complete_target=True)
    rule = DummyRule()

    obs = Observation("CALL_METHOD", "x", "a.py", "runtime", data={"model": "non.existent.model"})
    res = resolve_target_model_absent_certain(rule, obs, complete_index, {})

    # Confirmed absent when index is complete and free of parse errors
    assert res.state is EvidenceState.SATISFIED
    assert res.target_context["absent"] is True


def test_complete_target_coverage_with_python_syntax_error_is_unknown():
    """If target indexing encountered Python syntax errors, model absence is UNKNOWN."""
    syntax_error_diag = [{
        "code": "TARGET_PYTHON_SYNTAX_ERROR",
        "module": "account",
        "message": "Syntax error parsing models",
    }]
    index_with_errors = _build_test_index(is_complete_target=True, diagnostics=syntax_error_diag)
    rule = DummyRule()

    obs = Observation("CALL_METHOD", "x", "a.py", "runtime", data={"model": "non.existent.model"})
    res = resolve_target_model_absent_certain(rule, obs, index_with_errors, {})

    assert res.state is EvidenceState.UNKNOWN
    assert "incomplete" in res.reason.lower()


def test_module_exists_with_xml_indexing_diagnostic_missing_xmlid_is_unknown():
    """module exists + XML indexing diagnostic + missing XMLID -> UNKNOWN."""
    xml_diag = [{
        "code": "TARGET_XML_SYNTAX_ERROR",
        "module": "sale",
        "message": "Strict XML parse failed for sale/views/corrupt.xml",
    }]
    index_with_xml_error = _build_test_index(diagnostics=xml_diag)
    rule = DummyRule()

    obs = Observation("XML_RECORD", "x", "a.xml", "runtime", data={"xmlid": "sale.missing_view"})
    res = resolve_target_xmlid_absent_certain(rule, obs, index_with_xml_error, {})

    # MUST be UNKNOWN because sale module had XML syntax errors
    assert res.state is EvidenceState.UNKNOWN
    assert "incomplete" in res.reason.lower()


def test_module_exists_with_clean_xml_missing_xmlid_is_absent_certain():
    """module exists + clean XML coverage + missing XMLID -> ABSENT_CERTAIN."""
    clean_index = _build_test_index(diagnostics=[])
    rule = DummyRule()

    obs = Observation("XML_RECORD", "x", "a.xml", "runtime", data={"xmlid": "sale.non_existent_xmlid"})
    res = resolve_target_xmlid_absent_certain(rule, obs, clean_index, {})

    assert res.state is EvidenceState.SATISFIED
    assert res.target_context["absent"] is True


def test_unresolved_inheritance_is_unknown():
    """unresolved inheritance -> UNKNOWN."""
    index = _build_test_index(is_complete_target=True)
    rule = DummyRule()

    # custom.order inherits from <unknown>
    obs_field = Observation("FIELD_DEF", "x", "a.py", "runtime", data={"model": "custom.order", "field": "missing_f"})
    res_field = resolve_target_field_absent_certain(rule, obs_field, index, {})
    assert res_field.state is EvidenceState.UNKNOWN

    obs_method = Observation("CALL_METHOD", "x", "a.py", "runtime", data={"model": "custom.order", "method": "missing_m"})
    res_method = resolve_target_method_absent_certain(rule, obs_method, index, {})
    assert res_method.state is EvidenceState.UNKNOWN

    # Resolved model sale.order can prove absence
    obs_res_field = Observation("FIELD_DEF", "x", "a.py", "runtime", data={"model": "sale.order", "field": "non_existent_field"})
    res_res_field = resolve_target_field_absent_certain(rule, obs_res_field, index, {})
    assert res_res_field.state is EvidenceState.SATISFIED


def test_direct_parent_view_available():
    clean_index = _build_test_index(diagnostics=[])
    rule = DummyRule()

    # Missing view in clean module -> UNSATISFIED
    obs_missing = Observation("XPATH", "x", "a.xml", "runtime", data={"inherit_id": "sale.missing_view"})
    res_missing = resolve_direct_parent_view_available(rule, obs_missing, clean_index, {})
    assert res_missing.state is EvidenceState.UNSATISFIED

    # Missing view with XML error in module -> UNKNOWN
    xml_err_index = _build_test_index(diagnostics=[{"code": "TARGET_XML_SYNTAX_ERROR", "module": "sale"}])
    res_err = resolve_direct_parent_view_available(rule, obs_missing, xml_err_index, {})
    assert res_err.state is EvidenceState.UNKNOWN


def test_identity_extraction_precedence():
    """Precedence: evaluator context > observation.data > observation.context."""
    rule = DummyRule()
    clean_index = _build_test_index()

    # 1. Context fallback when data is missing
    obs_ctx_only = Observation("FIELD", "x", "a.py", "runtime", data={"name": "field_a"}, context={"model_name": "sale.order"})
    m, amb, r = extract_model_identity(obs_ctx_only, {})
    assert m == "sale.order"
    assert amb is False

    # 2. Data overrides context when compatible
    obs_both = Observation("FIELD", "x", "a.py", "runtime", data={"model": "sale.order", "name": "field_a"}, context={"model_name": "sale.order"})
    m2, amb2, r2 = extract_model_identity(obs_both, {})
    assert m2 == "sale.order"
    assert amb2 is False

    # 3. Evaluator context overrides everything
    m3, amb3, r3 = extract_model_identity(obs_both, {"model": "custom.order"})
    assert m3 == "custom.order"
    assert amb3 is False

    # Field precedence
    f, amb_f, _ = extract_field_identity(obs_ctx_only, {})
    assert f == "field_a"
    f_override, _, _ = extract_field_identity(obs_ctx_only, {"field": "override_field"})
    assert f_override == "override_field"

    # Method precedence
    obs_func = Observation("FUNCTION", "x", "a.py", "runtime", data={"name": "action_confirm"}, context={"model_name": "sale.order"})
    meth, _, _ = extract_method_identity(obs_func, {})
    assert meth == "action_confirm"
    meth_ov, _, _ = extract_method_identity(obs_func, {"method": "override_method"})
    assert meth_ov == "override_method"

    # XMLID precedence
    obs_xml = Observation("XML_RECORD", "x", "a.xml", "runtime", data={"id": "view_a"}, context={"view_xmlid": "view_a"})
    x_id, _, _ = extract_xmlid_identity(obs_xml, {})
    assert x_id == "view_a"
    x_ov, _, _ = extract_xmlid_identity(obs_xml, {"xmlid": "override_id"})
    assert x_ov == "override_id"

    # Parent XMLID precedence
    obs_parent = Observation("VIEW_INHERIT_ID", "x", "a.xml", "runtime", data={"parent_xmlid": "sale.view_order_form"}, context={"parent_xmlid": "sale.view_order_form"})
    p_id, _, _ = extract_parent_xmlid_identity(obs_parent, {})
    assert p_id == "sale.view_order_form"
    p_ov, _, _ = extract_parent_xmlid_identity(obs_parent, {"parent_xmlid": "override.parent"})
    assert p_ov == "override.parent"


def test_identity_extraction_conflicts_and_ambiguity_yield_unknown():
    """Conflicting data/context or ambiguous model certainty yields UNKNOWN evidence."""
    rule = DummyRule()
    clean_index = _build_test_index(is_complete_target=True)

    # 1. Model certainty UNKNOWN in context -> resolver yields UNKNOWN
    obs_uncertain = Observation(
        "FIELD", "x", "a.py", "runtime",
        data={"name": "field_b"},
        context={"model_name": "sale.order", "model_certainty": "unknown"},
    )
    m, amb, r = extract_model_identity(obs_uncertain, {})
    assert amb is True
    assert "unknown" in r.lower()

    res_model_pres = resolve_target_model_present(rule, obs_uncertain, clean_index, {})
    assert res_model_pres.state is EvidenceState.UNKNOWN
    assert res_model_pres.details.get("ambiguous") is True

    res_model_abs = resolve_target_model_absent_certain(rule, obs_uncertain, clean_index, {})
    assert res_model_abs.state is EvidenceState.UNKNOWN
    assert res_model_abs.details.get("ambiguous") is True

    res_field_pres = resolve_target_field_present(rule, obs_uncertain, clean_index, {})
    assert res_field_pres.state is EvidenceState.UNKNOWN
    assert res_field_pres.details.get("ambiguous") is True

    # 2. Conflicting model identities: data vs context
    obs_conflict_model = Observation(
        "FIELD", "x", "a.py", "runtime",
        data={"model": "sale.order", "name": "field_c"},
        context={"model_name": "account.move"},
    )
    m_conf, amb_conf, r_conf = extract_model_identity(obs_conflict_model, {})
    assert amb_conf is True
    assert "Conflict" in r_conf

    res_conf = resolve_target_model_present(rule, obs_conflict_model, clean_index, {})
    assert res_conf.state is EvidenceState.UNKNOWN
    assert res_conf.details.get("ambiguous") is True

    # 3. Conflicting field identities: data vs context
    obs_conflict_field = Observation(
        "FIELD", "x", "a.py", "runtime",
        data={"field": "field_x"},
        context={"model_name": "sale.order", "field": "field_y"},
    )
    res_field_conf = resolve_target_field_present(rule, obs_conflict_field, clean_index, {})
    assert res_field_conf.state is EvidenceState.UNKNOWN

    # 4. Conflicting method identities: data vs context
    obs_conflict_meth = Observation(
        "FUNCTION", "x", "a.py", "runtime",
        data={"method": "meth_x"},
        context={"model_name": "sale.order", "method": "meth_y"},
    )
    res_meth_conf = resolve_target_method_present(rule, obs_conflict_meth, clean_index, {})
    assert res_meth_conf.state is EvidenceState.UNKNOWN

    # 5. Conflicting XMLIDs: data vs context
    obs_conflict_xml = Observation(
        "XML_RECORD", "x", "a.xml", "runtime",
        data={"xmlid": "sale.view_x"},
        context={"xmlid": "sale.view_y"},
    )
    res_xml_conf = resolve_target_xmlid_present(rule, obs_conflict_xml, clean_index, {})
    assert res_xml_conf.state is EvidenceState.UNKNOWN

    # 6. Conflicting parent XMLIDs: data vs context
    obs_conflict_parent = Observation(
        "VIEW_INHERIT_ID", "x", "a.xml", "runtime",
        data={"parent_xmlid": "sale.view_parent_x"},
        context={"parent_xmlid": "sale.view_parent_y"},
    )
    res_parent_conf = resolve_direct_parent_view_available(rule, obs_conflict_parent, clean_index, {})
    assert res_parent_conf.state is EvidenceState.UNKNOWN
