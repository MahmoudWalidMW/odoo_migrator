"""Tests for RuleEngine finding generation, determinism, and evidence typing."""

from odoo_migrator.domain.enums import Confidence, EvidenceType, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.finding import compute_fingerprint
from odoo_migrator.rules.engine import RuleEngine, map_source_evidence_type
from odoo_migrator.rules.evaluation import (
    EvaluatorRegistry,
    get_default_evaluator_registry,
    source_observation_evaluator,
)
from odoo_migrator.rules.registry import (
    EvidenceRequirement,
    RuleDefinition,
    RuleLifecycle,
    RuleRegistry,
)
from odoo_migrator.scanners import PythonScanner, XmlScanner
from odoo_migrator.scanners.models import Observation, SourceSpan
from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import (
    SourceOrigin,
    TargetFieldInfo,
    TargetIndexData,
    TargetIndexMetadata,
    TargetLocation,
    TargetModelInfo,
    TargetModuleInfo,
    TargetViewInfo,
)


def _make_synthetic_rule(
    rule_id: str = "TEST-SYNTHETIC-001",
    evaluator_id: str = "source_observation",
    evidence_requirements: tuple[EvidenceRequirement, ...] = (EvidenceRequirement.SOURCE_OBSERVATION,),
    lifecycle: RuleLifecycle = RuleLifecycle.PROMOTED,
) -> RuleDefinition:
    return RuleDefinition(
        rule_id=rule_id,
        title="Synthetic rule title",
        explanation="Synthetic rule explanation.",
        suggestion="Review manually.",
        observation_kinds=("TEST_KIND",),
        packs=("target_19",),
        from_min=16,
        from_max=16,
        to_min=19,
        to_max=19,
        scopes=(Scope.RUNTIME,),
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.FORBIDDEN,
        evidence_requirements=evidence_requirements,
        evaluator_id=evaluator_id,
        lifecycle=lifecycle,
        positive_fixtures=("pos.py",),
        negative_fixtures=("neg.py",),
    )


def test_deterministic_findings_and_fingerprints():
    rule = _make_synthetic_rule()
    registry = RuleRegistry([rule])
    engine = RuleEngine(registry)

    obs = Observation("TEST_KIND", "symbol", "models/order.py", "runtime", span=SourceSpan(15), scanner="python_ast")

    first_run = engine.evaluate([obs], None)
    second_run = engine.evaluate([obs], None)

    assert len(first_run) == 1
    assert len(second_run) == 1
    finding = first_run[0]

    expected_fp = compute_fingerprint("TEST-SYNTHETIC-001", "symbol/models/order.py", "TEST_KIND:15")
    assert finding.fingerprint == expected_fp
    assert finding.fingerprint == second_run[0].fingerprint
    assert finding.title == rule.title
    assert finding.message == rule.explanation
    assert finding.suggestion == rule.suggestion


def test_module_relative_identity_prevents_cross_addon_dedup_and_matches_absolute_paths():
    rule = _make_synthetic_rule()
    engine = RuleEngine(RuleRegistry([rule]))
    relative = Observation("TEST_KIND", "mod_a", "__manifest__.py", "runtime", span=SourceSpan(1), scanner="python_ast")
    absolute = Observation("TEST_KIND", "mod_a", "/tmp/project/mod_a/__manifest__.py", "runtime", span=SourceSpan(1), scanner="python_ast")
    other = Observation("TEST_KIND", "mod_b", "__manifest__.py", "runtime", span=SourceSpan(1), scanner="python_ast")
    first = engine.evaluate([relative])[0]
    second = engine.evaluate([absolute])[0]
    both = engine.evaluate([relative, other])
    assert first.fingerprint == second.fingerprint
    assert len(both) == 2


def test_observation_match_alone_generates_no_finding_when_evaluator_rejects():
    # Rule requires target evidence that the model is absent
    rule = _make_synthetic_rule(
        evaluator_id="target_backed",
        evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_MODEL_ABSENT_CERTAIN),
    )
    registry = RuleRegistry([rule])
    engine = RuleEngine(registry)

    # Observation matches kind TEST_KIND, but target index has the model -> target evidence fails
    loc = TargetLocation(SourceOrigin.COMMUNITY, "sale", "models/sale.py", 1)
    target_index = TargetSourceIndex(
        TargetIndexData(
            modules={"sale": TargetModuleInfo("sale", SourceOrigin.COMMUNITY, "sale/__manifest__.py")},
            models={"existing.model": [TargetModelInfo("existing.model", "ExistingModel", [], {}, loc)]},
        )
    )
    obs = Observation("TEST_KIND", "symbol", "models/order.py", "runtime", span=SourceSpan(10), scanner="python_ast", data={"model": "existing.model"})

    findings = engine.evaluate([obs], target_index)
    # Observation match alone is insufficient: NO findings created!
    assert len(findings) == 0


def test_target_evidence_preserved_in_finding():
    rule = _make_synthetic_rule(
        evaluator_id="target_backed",
        evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_MODEL_ABSENT_CERTAIN),
    )
    registry = RuleRegistry([rule])
    engine = RuleEngine(registry)

    loc = TargetLocation(SourceOrigin.COMMUNITY, "sale", "models/sale.py", 1)
    target_index = TargetSourceIndex(
        TargetIndexData(
            metadata=TargetIndexMetadata(is_complete_target=True),
            modules={"sale": TargetModuleInfo("sale", SourceOrigin.COMMUNITY, "sale/__manifest__.py")},
            models={"sale.order": [TargetModelInfo("sale.order", "SaleOrder", [], {}, loc)]},
        )
    )
    obs = Observation("TEST_KIND", "symbol", "models/order.py", "runtime", span=SourceSpan(10), scanner="python_ast", data={"model": "removed.model"})

    findings = engine.evaluate([obs], target_index)
    assert len(findings) == 1
    finding = findings[0]

    # Finding contains both source evidence and target evidence
    evidence_types = [e.evidence_type for e in finding.evidence]
    assert EvidenceType.AST in evidence_types
    assert EvidenceType.TARGET_SOURCE in evidence_types

    # Target context is populated and never fabricated
    assert finding.target_context.get("model") == "removed.model"
    assert finding.target_context.get("absent") is True


def test_unknown_scope_observation_never_becomes_runtime_blocker():
    """Rule with BLOCKER impact evaluated on UNKNOWN observation never becomes a runtime blocker."""
    rule = _make_synthetic_rule(rule_id="TEST-BLOCKER-001")
    # Rule has Impact.BLOCKER
    rule = RuleDefinition(
        rule_id="TEST-BLOCKER-001",
        title="Blocker rule",
        explanation="Exp",
        suggestion="Sug",
        observation_kinds=("TEST_KIND",),
        packs=("target_19",),
        from_min=16,
        from_max=16,
        to_min=19,
        to_max=19,
        scopes=(Scope.RUNTIME,),
        impact=Impact.BLOCKER,
        confidence=Confidence.CONFIRMED,
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.FORBIDDEN,
        evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
        evaluator_id="source_observation",
        lifecycle=RuleLifecycle.PROMOTED,
        positive_fixtures=("pos.py",),
        negative_fixtures=("neg.py",),
    )
    registry = RuleRegistry([rule])
    engine = RuleEngine(registry)

    # Observation is Scope.UNKNOWN
    obs = Observation("TEST_KIND", "sym", "a.py", "unknown", span=SourceSpan(1), scanner="python_ast")
    findings = engine.evaluate([obs], None)
    assert len(findings) == 1
    finding = findings[0]

    # Finding is NOT a runtime blocker
    assert finding.impact is not Impact.BLOCKER
    assert finding.impact is Impact.COMPATIBILITY
    assert engine.scope_policy.is_runtime_blocker(finding.impact, finding.scope) is False


def test_candidate_and_rejected_rules_generate_no_findings():
    candidate_rule = _make_synthetic_rule("TEST-CAND-001", lifecycle=RuleLifecycle.CANDIDATE_GENERIC)
    rejected_rule = _make_synthetic_rule("TEST-REJ-001", lifecycle=RuleLifecycle.REJECTED)
    registry = RuleRegistry([candidate_rule, rejected_rule])
    engine = RuleEngine(registry)

    obs = Observation("TEST_KIND", "sym", "a.py", "runtime", span=SourceSpan(1), scanner="python_ast")
    findings = engine.evaluate([obs], None)
    assert len(findings) == 0


def test_source_evidence_typing_mapping():
    assert map_source_evidence_type("python_ast") is EvidenceType.AST
    assert map_source_evidence_type("xml_lxml") is EvidenceType.XML
    assert map_source_evidence_type("manifest") is EvidenceType.MANIFEST
    assert map_source_evidence_type("javascript_syntax") is EvidenceType.ASSET
    assert map_source_evidence_type("unknown_scanner") is EvidenceType.HEURISTIC


def test_real_python_scanner_to_rule_engine_integration():
    """Real PythonScanner observations fed directly into RuleEngine evaluation."""
    code_certain = """
from odoo import models, fields

class CustomPartner(models.Model):
    _name = "res.partner"

    custom_notes = fields.Char("Notes")
"""
    # 1. Scan with real PythonScanner
    observations = PythonScanner.scan_text(code_certain, module="sale", file="models/partner.py")
    assert any(o.kind == "FIELD" for o in observations)

    # 2. Rule targets FIELD and requires target model presence
    rule = _make_synthetic_rule(
        rule_id="RULE-PY-INTEGRATION",
        evaluator_id="target_backed",
        evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_MODEL_PRESENT),
    )
    rule = RuleDefinition(
        rule_id=rule.rule_id,
        title=rule.title,
        explanation=rule.explanation,
        suggestion=rule.suggestion,
        observation_kinds=("FIELD",),
        packs=rule.packs,
        from_min=rule.from_min,
        from_max=rule.from_max,
        to_min=rule.to_min,
        to_max=rule.to_max,
        scopes=rule.scopes,
        impact=rule.impact,
        confidence=rule.confidence,
        fix_policy=rule.fix_policy,
        fix_risk=rule.fix_risk,
        evidence_requirements=rule.evidence_requirements,
        evaluator_id=rule.evaluator_id,
        lifecycle=rule.lifecycle,
        positive_fixtures=rule.positive_fixtures,
        negative_fixtures=rule.negative_fixtures,
    )
    engine = RuleEngine(RuleRegistry([rule]))

    # 3. Target index has res.partner
    loc = TargetLocation(SourceOrigin.COMMUNITY, "base", "models/res_partner.py", 1)
    target_index = TargetSourceIndex(
        TargetIndexData(
            modules={"base": TargetModuleInfo("base", SourceOrigin.COMMUNITY, "base/__manifest__.py")},
            models={"res.partner": [TargetModelInfo("res.partner", "ResPartner", [], {}, loc)]},
        )
    )

    findings = engine.evaluate(observations, target_index)
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_id == "RULE-PY-INTEGRATION"
    assert f.target_context.get("model") == "res.partner"
    assert any(e.evidence_type is EvidenceType.AST for e in f.evidence)
    assert any(e.evidence_type is EvidenceType.TARGET_SOURCE for e in f.evidence)

    # 4. If class has dynamic/uncertain model declaration -> no finding produced
    code_uncertain = """
from odoo import models, fields

class DynamicClass(models.Model):
    _inherit = [get_model()]

    some_field = fields.Char("Some")
"""
    obs_uncertain = PythonScanner.scan_text(code_uncertain, module="sale", file="models/dynamic.py")
    findings_uncertain = engine.evaluate(obs_uncertain, target_index)
    assert len(findings_uncertain) == 0


def test_real_xml_scanner_to_rule_engine_integration():
    """Real XmlScanner observations fed directly into RuleEngine evaluation."""
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<odoo>
    <record id="view_partner_form_inherit" model="ir.ui.view">
        <field name="name">res.partner.form.inherit</field>
        <field name="model">res.partner</field>
        <field name="inherit_id" ref="base.view_partner_form"/>
        <field name="arch" type="xml">
            <xpath expr="//field[@name='name']" position="after">
                <field name="custom_notes"/>
            </xpath>
        </field>
    </record>
</odoo>
"""
    # 1. Scan with real XmlScanner
    observations = XmlScanner.scan_text(xml_content, module="sale", file="views/partner_views.xml")
    assert any(o.kind == "XPATH" for o in observations)

    # 2. Rule targets XPATH and requires direct parent view available
    rule = RuleDefinition(
        rule_id="RULE-XML-INTEGRATION",
        title="XML Parent View Check",
        explanation="Parent view must be resolvable.",
        suggestion="Ensure parent view exists.",
        observation_kinds=("XPATH",),
        packs=("target_19",),
        from_min=16,
        from_max=16,
        to_min=19,
        to_max=19,
        scopes=(Scope.RUNTIME,),
        impact=Impact.COMPATIBILITY,
        confidence=Confidence.HIGH,
        fix_policy=FixPolicy.MANUAL,
        fix_risk=FixRisk.FORBIDDEN,
        evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.DIRECT_PARENT_VIEW_AVAILABLE),
        evaluator_id="target_backed",
        lifecycle=RuleLifecycle.PROMOTED,
        positive_fixtures=("pos.xml",),
        negative_fixtures=("neg.xml",),
    )
    engine = RuleEngine(RuleRegistry([rule]))

    # 3. Target index with parent view
    loc = TargetLocation(SourceOrigin.COMMUNITY, "base", "views/partner_views.xml", 5)
    target_index = TargetSourceIndex(
        TargetIndexData(
            modules={"base": TargetModuleInfo("base", SourceOrigin.COMMUNITY, "base/__manifest__.py")},
            views={"base.view_partner_form": TargetViewInfo(xmlid="base.view_partner_form", name="res.partner.form", model="res.partner", location=loc, arch="<form/>")},
        )
    )

    findings = engine.evaluate(observations, target_index)
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_id == "RULE-XML-INTEGRATION"
    assert f.target_context.get("parent_xmlid") == "base.view_partner_form"
    assert any(e.evidence_type is EvidenceType.XML for e in f.evidence)
    assert any(e.evidence_type is EvidenceType.TARGET_SOURCE for e in f.evidence)
