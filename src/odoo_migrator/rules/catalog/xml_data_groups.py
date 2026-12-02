"""Domain-grouped migration rules and evaluators (xml_data_groups)."""

from typing import Any
import ast
import re
from lxml import etree
from odoo_migrator.domain.enums import Confidence, EvidenceType, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.evidence import Evidence
from odoo_migrator.rules.evaluation import (
    EvaluationState,
    EvidenceResolution,
    EvidenceState,
    RuleEvaluationResult,
    get_default_evaluator_registry,
    resolve_direct_parent_view_available,
    resolve_target_model_absent_certain,
    resolve_target_xmlid_absent_certain,
)
from odoo_migrator.rules.registry import EvidenceRequirement, RuleDefinition, RuleLifecycle, RuleRegistry
from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import InheritanceCertainty

from .common import (
    REMOVED_OR_MOVED_METHODS,
    REMOVED_CORE_FIELDS,
    ODOO19_UNKNOWN_FIELD_PARAMETERS,
    DIRECT_RENAMED_FIELDS,
    AMBIGUOUS_RENAMED_FIELDS,
    SQL_LEGACY_TOKENS,
    SQL_LEGACY_FIELD_MAP,
    SQL_TABLE_MODEL_MAP,
    _MAGIC_ORM_FIELDS,
    KNOWN_COMODEL_MODULE_MAP,
    _REMOVED_COMPANY_OUTSTANDING_ACCOUNT_FIELDS,
    _QWEB_PARTNER_MOBILE_RE,
    _hasclass,
    _resolve_effective_xml_view_model,
    _sql_select_columns,
    remap_field_path,
    _resolve_visible_dependencies,
    _compose_project_view_arch,
)


def _eval_js_legacy_define(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match ODOO_DEFINE observations."""
    if observation.kind != "ODOO_DEFINE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ODOO_DEFINE observation.")

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="Legacy odoo.define() module pattern detected.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="ODOO_DEFINE observation in JavaScript source.",
                details=observation.data or {},
            ),
        ),
    )


JS17_ODOO_DEFINE = RuleDefinition(
    rule_id="JS17-LEGACY-DEFINE-001",
    title="Legacy odoo.define() module system",
    explanation=(
        "odoo.define() is the legacy Odoo JavaScript module system deprecated in Odoo 17. "
        "Odoo 17+ uses native ES modules (OWL). Runtime custom code using odoo.define() "
        "should be reviewed for migration."
    ),
    suggestion="Review and migrate to ES module syntax. Manual migration required.",
    observation_kinds=("ODOO_DEFINE",),
    packs=("16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME, Scope.VENDOR, Scope.DESCRIPTION),
    impact=Impact.BEHAVIOR,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="js_legacy_define",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_odoo_define.js",),
    negative_fixtures=(
        "tests/fixtures/negative/js_es_module.js",
        "tests/fixtures/negative/js_odoo_define_vendor.js",
    ),
)


def _eval_js_legacy_require(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match REQUIRE observations."""
    if observation.kind != "REQUIRE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a REQUIRE observation.")

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="Legacy require() call detected in JavaScript source.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="REQUIRE observation in JavaScript source.",
                details=observation.data or {},
            ),
        ),
    )


JS17_REQUIRE = RuleDefinition(
    rule_id="JS17-LEGACY-REQUIRE-001",
    title="Legacy require() in runtime custom JavaScript",
    explanation=(
        "require() is the legacy Odoo module import pattern used with odoo.define(). "
        "In Odoo 17+, runtime custom code should use ES module imports."
    ),
    suggestion="Review and migrate require() calls to ES module imports.",
    observation_kinds=("REQUIRE",),
    packs=("16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BEHAVIOR,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="js_legacy_require",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_require.js",),
    negative_fixtures=(
        "tests/fixtures/negative/js_es_import.js",
        "tests/fixtures/negative/js_require_vendor.js",
    ),
)


def _eval_xml_cron_numbercall(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match CRON_FIELD observations where name='numbercall'."""
    if observation.kind != "CRON_FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CRON_FIELD observation.")

    field_name = (observation.data or {}).get("name")
    if field_name == "numbercall":
        target_version = int(context.get("target_version", 19))
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Removed field 'numbercall' on ir.cron record in Odoo {target_version}.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="CRON_FIELD with name='numbercall' on ir.cron record.",
                    details=observation.data or {},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a numbercall cron field.")


XML19_CRON_NUMBERCALL = RuleDefinition(
    rule_id="XML19-CRON-NUMBERCALL-001",
    title="Removed 'numbercall' field on ir.cron records in Odoo 18+",
    explanation=(
        "The 'numbercall' field on ir.cron was removed in Odoo 18/19. "
        "Data files setting <field name=\"numbercall\"> fail to load during module installation or upgrade."
    ),
    suggestion="Remove <field name=\"numbercall\"> from ir.cron XML records.",
    observation_kinds=("CRON_FIELD",),
    packs=("17_to_18", "18_to_19", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_cron_numbercall",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_cron_numbercall.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_cron_modern.xml",
        "tests/fixtures/negative/xml_no_attrs.xml",
    ),
)


def _eval_xml_cron_doall(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match the removed ir.cron.doall field while preserving its manual semantics."""
    if observation.kind != "CRON_FIELD" or (observation.data or {}).get("name") != "doall":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ir.cron doall field.")
    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"The ir.cron.doall field is not available in the Odoo {target_version} target model.",
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="An ir.cron record contains the removed doall field.",
            details=dict(observation.data or {}),
        ),),
    )


XML19_CRON_DOALL = RuleDefinition(
    rule_id="XML19-CRON-DOALL-001",
    title="Removed ir.cron.doall field in Odoo 18+",
    explanation=(
        "The ir.cron.doall field was removed from the ir.cron model in Odoo 18/19."
    ),
    suggestion="Remove <field name='doall'>...</field> from the ir.cron record.",
    observation_kinds=("CRON_FIELD",),
    packs=("17_to_18", "18_to_19", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_cron_doall",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_cron_doall.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_cron_modern.xml",),
)


def _eval_xml_removed_groups_fields(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Report Odoo 19 groups/category field changes without applying semantic rewrites."""
    if observation.kind != "XML_FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML field.")
    data = observation.data or {}
    name = data.get("name")
    model = (observation.context or {}).get("record_model")
    if name == "users" and model == "res.groups":
        if rule.rule_id != "XML19-RES-GROUPS-USERS-001":
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Handled by XML19-RES-GROUPS-USERS-001.")
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="res.groups.users was renamed to user_ids in Odoo 19.",
            target_context={"model": model, "field": name, "replacement": "user_ids", "record_xmlid": (observation.context or {}).get("view_xmlid")},
            evidence=(EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="A res.groups record uses the legacy users field.",
                details={"model": model, "field": name, "replacement": "user_ids"},
            ),),
        )
    if name == "groups_id" and model in {"res.users", "ir.ui.view", "ir.ui.menu", "ir.actions.act_window", "ir.actions.server", "ir.actions.report", "website.page.properties"}:
        if rule.rule_id != "XML19-FIELD-GROUPS-ID-001":
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Handled by XML19-FIELD-GROUPS-ID-001.")
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"{model}.groups_id was renamed to group_ids in Odoo 19.",
            target_context={"model": model, "field": name, "record_xmlid": (observation.context or {}).get("view_xmlid"), "source_ref": data.get("ref"), "source_eval": data.get("eval")},
            evidence=(EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="An affected technical model uses groups_id.",
                details={"model": model, "field": name, "replacement": "group_ids", "record_xmlid": (observation.context or {}).get("view_xmlid"), "source_ref": data.get("ref"), "source_eval": data.get("eval")},
            ),),
        )
    if name == "category_id" and model == "res.groups":
        old_cat = str(data.get("ref") or data.get("eval") or data.get("text") or "")
        is_hidden = "module_category_hidden" in old_cat
        if is_hidden:
            if rule.rule_id == "XML19-RES-GROUPS-CATEGORY-HIDDEN-001":
                return RuleEvaluationResult(
                    state=EvaluationState.MATCH,
                    reason="res.groups.category_id was removed in Odoo 19; hidden category can be safely removed.",
                    target_context={"model": model, "field": name, "group_xmlid": (observation.context or {}).get("view_xmlid"), "old_category_xmlid": old_cat},
                    evidence=(EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason="A res.groups record uses obsolete category_id='base.module_category_hidden'.",
                        details={"model": model, "field": name, "old_category_xmlid": old_cat},
                    ),),
                )
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Handled by XML19-RES-GROUPS-CATEGORY-HIDDEN-001.")

        if rule.rule_id == "XML19-RES-GROUPS-CATEGORY-HIDDEN-001" or rule.rule_id == "XML19-FIELD-GROUPS-ID-001":
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Handled by XML19-REMOVED-GROUP-FIELDS-001.")

        cat_ref = data.get("ref") or "category_xmlid"
        priv_id = f"res_groups_privilege_{cat_ref.split('.')[-1]}"
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="res.groups.category_id was replaced by privilege_id in Odoo 19 and requires privilege migration.",
            target_context={"model": model, "field": name, "group_xmlid": (observation.context or {}).get("view_xmlid"), "old_category_xmlid": old_cat},
            evidence=(EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=(
                    f"res.groups.category_id was replaced by privilege_id in Odoo 19. "
                    f"Define a privilege in XML:\n"
                    f"<record id='{priv_id}' model='res.groups.privilege'>\n"
                    f"    <field name='name'>Feature Name</field>\n"
                    f"    <field name='category_id' ref='{cat_ref}'/>\n"
                    f"</record>\n"
                    f"Then in this group record, replace category_id with:\n"
                    f"<field name='privilege_id' ref='{priv_id}'/>"
                ),
                details={
                    "model": model,
                    "field": name,
                    "replacement": "privilege_id",
                    "suggested_privilege_xmlid": priv_id,
                    "category_ref": cat_ref,
                    "group_xmlid": (observation.context or {}).get("view_xmlid"),
                    "old_category_xmlid": old_cat,
                    "source_ref": data.get("ref"),
                    "source_eval": data.get("eval"),
                },
            ),),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an affected Odoo 19 groups field.")


XML19_REMOVED_GROUP_FIELDS = RuleDefinition(
    rule_id="XML19-REMOVED-GROUP-FIELDS-001",
    title="Odoo 19 res.groups category_id migration to res.groups.privilege",
    explanation=(
        "Odoo 19 replaced res.groups.category_id with privilege_id referencing a res.groups.privilege record."
    ),
    suggestion="Migrate res.groups category_id to a res.groups.privilege record and privilege_id, or remove external category_id.",
    observation_kinds=("XML_FIELD",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_removed_groups_fields",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_removed_group_fields.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


XML19_RES_GROUPS_CATEGORY_HIDDEN = RuleDefinition(
    rule_id="XML19-RES-GROUPS-CATEGORY-HIDDEN-001",
    title="Obsolete category_id='base.module_category_hidden' on res.groups in Odoo 19",
    explanation=(
        "In Odoo 19, res.groups no longer has a category_id field. "
        "Groups previously assigned to 'base.module_category_hidden' are now standard technical groups without a privilege. "
        "The category_id field definition can be safely removed."
    ),
    suggestion="Remove <field name='category_id' ref='base.module_category_hidden'/> from the res.groups record.",
    observation_kinds=("XML_FIELD",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_removed_groups_fields",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_res_groups_category_hidden.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


XML19_FIELD_GROUPS_ID = RuleDefinition(
    rule_id="XML19-FIELD-GROUPS-ID-001",
    title="Technical record uses renamed groups_id field in Odoo 19",
    explanation=(
        "In Odoo 19, the Many2many field 'groups_id' on technical models "
        "(res.users, ir.ui.view, ir.ui.menu, ir.actions.act_window, ir.actions.server, "
        "ir.actions.report, website.page.properties) was renamed to 'group_ids'."
    ),
    suggestion="Rename <field name='groups_id'...> to <field name='group_ids'...>.",
    observation_kinds=("XML_FIELD",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_removed_groups_fields",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_removed_group_fields.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


XML19_RES_GROUPS_USERS = RuleDefinition(
    rule_id="XML19-RES-GROUPS-USERS-001",
    title="res.groups users field renamed in Odoo 19",
    explanation="The res.groups.users field was renamed to res.groups.user_ids in Odoo 19.",
    suggestion="Rename <field name='users' .../> to <field name='user_ids' .../>.",
    observation_kinds=("XML_FIELD",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_removed_groups_fields",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_res_groups_users.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_xml_record_ref_remap(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_FIELD_REF or XML_ELEMENT_GROUPS referencing obsolete XML IDs with known remappings."""
    if observation.kind not in ("XML_FIELD_REF", "XML_ELEMENT_GROUPS"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD_REF or XML_ELEMENT_GROUPS observation.")
    from odoo_migrator.migration_knowledge.versioned_knowledge import get_xml_ref_remaps
    target_version = int(context.get("target_version", 19))
    xml_ref_remaps = get_xml_ref_remaps(target_version)
    data = observation.data or {}
    matched_refs: list[tuple[str, str]] = []
    if observation.kind == "XML_FIELD_REF":
        ref = data.get("ref", "")
        if ref in xml_ref_remaps:
            matched_refs.append((ref, xml_ref_remaps[ref]))
    elif observation.kind == "XML_ELEMENT_GROUPS":
        groups = [g.strip() for g in data.get("groups", "").split(",") if g.strip()]
        for g in groups:
            if g in xml_ref_remaps:
                matched_refs.append((g, xml_ref_remaps[g]))
    if matched_refs:
        old_ref, new_ref = matched_refs[0]
        can_auto_remap = (
            target_index is None
            or target_index.has_xmlid(new_ref)
            or (
                "." in new_ref
                and new_ref.split(".", 1)[-1].startswith("model_")
                and target_index.has_model(new_ref.split(".", 1)[-1][len("model_"):].replace("_", "."))
            )
        )
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"XML reference '{old_ref}' was renamed or moved to '{new_ref}' in Odoo {target_version}.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"XML references obsolete XML ID '{old_ref}'.",
                    details={"matched_refs": matched_refs},
                ),
            ),
            target_context={
                "fix_policy": FixPolicy.SAFE_AUTO if can_auto_remap else FixPolicy.MANUAL,
                "fix_risk": FixRisk.MECHANICAL if can_auto_remap else FixRisk.SEMANTIC,
            },
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No obsolete XML reference found.")


XML19_RECORD_REF_REMAP = RuleDefinition(
    rule_id="XML19-RECORD-REF-REMAP-001",
    title="XML record ref or groups attribute references obsolete XML ID",
    explanation=(
        "An XML element references an XML ID or group that was moved or renamed in the target Odoo version (e.g. 'hr_contract.model_hr_contract' -> 'hr.model_hr_version')."
    ),
    suggestion="Update the ref or groups attribute to the target Odoo XML ID.",
    observation_kinds=("XML_FIELD_REF", "XML_ELEMENT_GROUPS"),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(
        EvidenceRequirement.SOURCE_OBSERVATION,
    ),
    evaluator_id="xml_record_ref_remap",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_inherit_missing.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_inherit_valid.xml",),
)


def _eval_xml_view_id_eval_bare(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_FIELD_EVAL_BARE_REF where eval='xml_id' is used instead of ref='xml_id'."""
    if observation.kind != "XML_FIELD_EVAL_BARE_REF":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD_EVAL_BARE_REF observation.")
    data = observation.data or {}
    field_name = data.get("name")
    identifier = data.get("identifier")
    if not field_name or not identifier:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Missing field name or identifier.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"XML field '{field_name}' uses eval='{identifier}' without ref(), causing NameError. Use ref='{identifier}' instead.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Bare XML ID '{identifier}' passed to eval attribute.",
                details={"field": field_name, "identifier": identifier},
            ),
        ),
        target_context={"field": field_name, "identifier": identifier},
    )


XML19_FIELD_EVAL_BARE_REF = RuleDefinition(
    rule_id="XML19-FIELD-EVAL-BARE-REF-001",
    title="XML field uses bare record ID in eval instead of ref()",
    explanation=(
        "An XML field passes an identifier to eval='...' without wrapping it in ref(), causing a NameError at runtime. "
        "For relational references, use ref='...' instead."
    ),
    suggestion="Change eval='...' to ref='...'.",
    observation_kinds=("XML_FIELD_EVAL_BARE_REF",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(
        EvidenceRequirement.SOURCE_OBSERVATION,
    ),
    evaluator_id="xml_view_id_eval_bare",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_id_eval_bare.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_inherit_valid.xml",),
)


def _eval_xml_act_window_target_inline(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match ACT_WINDOW_TARGET observations where target='inline'."""
    if observation.kind != "ACT_WINDOW_TARGET":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ACT_WINDOW_TARGET observation.")
    val = str((observation.data or {}).get("value") or "").strip()
    if val == "inline":
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="ir.actions.act_window target='inline' is obsolete in Odoo 19 (views open in standard 'current' target).",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Action specifies <field name='target'>inline</field>.",
                    details={"value": val, "record_id": (observation.data or {}).get("record_id")},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Action target is not 'inline'.")


XML19_ACT_WINDOW_TARGET_INLINE = RuleDefinition(
    rule_id="XML19-ACT-WINDOW-TARGET-INLINE-001",
    title="Obsolete target='inline' on ir.actions.act_window in Odoo 19",
    explanation=(
        "The 'inline' target mode on ir.actions.act_window is obsolete in Odoo 19; standard actions open in the 'current' target."
    ),
    suggestion="Remove <field name='target'>inline</field> from the ir.actions.act_window record.",
    observation_kinds=("ACT_WINDOW_TARGET",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_act_window_target_inline",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_act_window_tree_mode.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_xml_report_tag(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match REPORT_TAG observations (<report .../> removed in Odoo 19)."""
    if observation.kind != "REPORT_TAG":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a REPORT_TAG observation.")
    data = observation.data or {}
    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"The <report> XML shortcut tag was removed in Odoo {target_version}; use <record model='ir.actions.report'> instead.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Detected deprecated <report> XML tag.",
                details=data,
            ),
        ),
    )


XML19_REPORT_TAG = RuleDefinition(
    rule_id="XML19-REPORT-TAG-001",
    title="Removed <report> XML shortcut tag in Odoo 17+",
    explanation=(
        "The legacy <report .../> XML shortcut tag was removed from Odoo's RNG schema and convert.py parser in Odoo 17+."
    ),
    suggestion="Convert <report .../> into an explicit <record id='...' model='ir.actions.report'> definition.",
    observation_kinds=("REPORT_TAG",),
    packs=("16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_report_tag",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_inherit_missing.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_xml_picking_inline_move_form(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XPATH targeting removed inline <form> inside move_ids_without_package / move_ids on stock.view_picking_form."""
    if observation.kind != "XPATH":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XPATH observation.")
    selector = str((observation.data or {}).get("selector") or "").strip()
    obs_ctx = observation.context or {}
    parent_xmlid = str(obs_ctx.get("parent_xmlid") or "").strip()
    view_model = str(obs_ctx.get("view_model") or "").strip()
    if (parent_xmlid == "stock.view_picking_form" or view_model == "stock.picking") and re.search(
        r"move_ids(?:_without_package)?['\"\]]*/form\b", selector
    ):
        target_version = int(context.get("target_version", 19))
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=(
                f"stock.view_picking_form no longer defines an inline <form> inside move_ids_without_package / move_ids in Odoo {target_version}. "
                "Migrate custom fields to 'stock.view_stock_move_operations' or the list subview, or unlink this view from __manifest__.py if redundant."
            ),
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"XPath '{selector}' targets removed inline move <form> in '{parent_xmlid}'.",
                    details={"selector": selector, "parent_xmlid": parent_xmlid},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Does not target inline move form on stock.picking.")


XML19_PICKING_INLINE_MOVE_FORM = RuleDefinition(
    rule_id="XML19-PICKING-INLINE-MOVE-FORM-001",
    title="XPath targets removed inline <form> inside stock.picking move_ids in Odoo 17+",
    explanation=(
        "Since Odoo 17, stock.view_picking_form no longer defines an inline <form> subview inside move_ids_without_package / move_ids. "
        "Detailed stock move form operations are handled by stock.view_stock_move_operations."
    ),
    suggestion="Move custom fields to inherit 'stock.view_stock_move_operations' or the list subview, or remove the obsolete view from __manifest__.py.",
    observation_kinds=("XPATH",),
    packs=("16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_picking_inline_move_form",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_xpath_broken.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_xpath_valid.xml",),
)


def _eval_xml_account_reports_template(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match QWEB_TEMPLATE inheriting removed or refactored account_reports templates in Odoo 19."""
    if observation.kind != "QWEB_TEMPLATE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a QWEB_TEMPLATE observation.")
    inherit_id = str((observation.data or {}).get("inherit_id") or "").strip()
    if not inherit_id:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No inherit_id on template.")

    target_version = int(context.get("target_version", 19))
    if inherit_id.startswith("account_reports.search_template"):
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=(
                f"Template inherits removed QWeb search template '{inherit_id}'. "
                "In Odoo 17–19, account_reports search filters were migrated to OWL components "
                "(AccountReportFilters / account_reports.AccountReportFiltersCustomizable). "
                "Remove this legacy QWeb template from __manifest__.py or migrate the filter to an OWL component extension."
            ),
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"QWeb template inherits removed '{inherit_id}'.",
                    details={"inherit_id": inherit_id, "template_id": (observation.data or {}).get("id")},
                ),
            ),
        )
    if inherit_id == "account_reports.filter_info_template" and target_version >= 19:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=(
                "Template inherits 'account_reports.filter_info_template', which was replaced by "
                "'account_reports.pdf_export_filters' in Odoo 19 (where filter data is passed via 'filters' instead of 'options')."
            ),
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="QWeb template inherits obsolete 'account_reports.filter_info_template'.",
                    details={
                        "inherit_id": inherit_id,
                        "replacement": "account_reports.pdf_export_filters",
                        "template_id": (observation.data or {}).get("id"),
                    },
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a legacy account_reports QWeb template.")


XML19_ACCOUNT_REPORTS_TEMPLATE = RuleDefinition(
    rule_id="XML19-ACCOUNT-REPORTS-TEMPLATE-001",
    title="QWeb template inherits removed or refactored account_reports template",
    explanation=(
        "In Odoo 17–19, account_reports replaced server-side QWeb search templates (account_reports.search_template*) "
        "with OWL components (AccountReportFilters), and in Odoo 19 replaced account_reports.filter_info_template with "
        "account_reports.pdf_export_filters."
    ),
    suggestion=(
        "For search_template*: migrate the filter to an OWL component extension or unlink the legacy XML file from __manifest__.py. "
        "For filter_info_template (Odoo 19): inherit 'account_reports.pdf_export_filters' and read filter values from the 'filters' dict."
    ),
    observation_kinds=("QWEB_TEMPLATE",),
    packs=("16_to_17", "18_to_19", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_account_reports_template",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_inherit_missing.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_inherit_valid.xml",),
)


def _eval_csv_duplicate_xmlid(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match CSV_DUPLICATE_XMLID observations."""
    if observation.kind != "CSV_DUPLICATE_XMLID":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CSV_DUPLICATE_XMLID observation.")
    data = observation.data or {}
    xmlid = data.get("xmlid") or data.get("normalized_xmlid") or ""
    first_line = data.get("first_line")
    dup_line = data.get("duplicate_line")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"Duplicate CSV external ID '{xmlid}' on line {dup_line} (first defined on line {first_line}); "
            "duplicate (module, name) rows overwrite each other or fail PostgreSQL ON CONFLICT batch upserts."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Duplicate CSV id '{xmlid}' at line {dup_line}.",
                details=dict(data),
            ),
        ),
    )


CSV19_ACL_DUPLICATE_ID = RuleDefinition(
    rule_id="CSV19-ACL-DUPLICATE-ID-001",
    title="Duplicate external ID in CSV data/ACL file",
    explanation=(
        "Having duplicate 'id' rows in the same CSV file (e.g., ir.model.access.csv) silently overwrites earlier "
        "ACL entries in Odoo 17–18 and causes a fatal PostgreSQL ON CONFLICT DO UPDATE error in Odoo 19."
    ),
    suggestion="Ensure every row in the CSV file has a unique external 'id' (e.g., suffix by group).",
    observation_kinds=("CSV_DUPLICATE_XMLID",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="csv_duplicate_xmlid",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_011_csv_acl_duplicate_id/before/security/ir.model.access.csv",),
    negative_fixtures=("tests/fixtures/incidents/inc_011_csv_acl_duplicate_id/after/security/ir.model.access.csv",),
)


def _eval_csv_removed_model_ref(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match CSV_REMOVED_MODEL_REF observations."""
    if observation.kind != "CSV_REMOVED_MODEL_REF":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CSV_REMOVED_MODEL_REF observation.")
    data = observation.data or {}
    model_xmlid = data.get("model_xmlid") or ""
    model_name = data.get("model_name") or ""
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"ACL CSV references removed Odoo 19 model '{model_name}' via '{model_xmlid}'.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"CSV row references '{model_xmlid}' ({model_name}).",
                details=dict(data),
            ),
        ),
    )


CSV19_ACL_REMOVED_MODEL = RuleDefinition(
    rule_id="CSV19-ACL-REMOVED-MODEL-001",
    title="ACL CSV references removed Odoo 19 core model",
    explanation=(
        "An ir.model.access.csv row references a core Odoo model removed in Odoo 19 "
        "(such as stock.valuation.layer or uom.category), causing module loading to fail "
        "with Missing required value for the field 'Model' (model_id)."
    ),
    suggestion="Remove or migrate the ACL rule targeting the removed Odoo 19 model.",
    observation_kinds=("CSV_REMOVED_MODEL_REF",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="csv_removed_model_ref",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_014_csv_acl_removed_model/before/security/ir.model.access.csv",),
    negative_fixtures=("tests/fixtures/incidents/inc_014_csv_acl_removed_model/after/security/ir.model.access.csv",),
)


def _eval_xml_record_update_missing(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_RECORD_UPDATE_EXT observations where target core XMLID is absent from target_index."""
    if observation.kind != "XML_RECORD_UPDATE_EXT" or target_index is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_RECORD_UPDATE_EXT observation or target index unavailable.")
    if not target_index.metadata.community_root:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target index community root unavailable.")
    data = observation.data or {}
    xmlid = str(data.get("xmlid") or "").strip()
    target_module = str(data.get("target_module") or "").strip()
    if not xmlid or not target_module:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Missing xmlid or target_module.")
    module_prefix = f"{target_module}."
    if not any(k.startswith(module_prefix) for k in target_index.data.xmlids):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Target module '{target_module}' is not in target XMLID index.")
    if target_index.has_xmlid(xmlid):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Target XMLID '{xmlid}' exists in target index.")
    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"External record update targets '{xmlid}', which does not exist in Odoo {target_version} target module '{target_module}'.",
        target_context={"xmlid": xmlid, "target_module": target_module, "model": data.get("model")},
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"<record id='{xmlid}'> updates an external record.",
                details=dict(data),
            ),
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.TARGET_XMLID_ABSENT_CERTAIN,
                reason=f"Target XMLID '{xmlid}' is absent from indexed module '{target_module}'.",
                details={"xmlid": xmlid, "target_module": target_module},
            ),
        ),
    )


XML19_RECORD_UPDATE_MISSING = RuleDefinition(
    rule_id="XML19-RECORD-UPDATE-MISSING-001",
    title="XML record updates an external XMLID absent in target Odoo version",
    explanation=(
        "A <record id='module.xmlid'> statement attempts to update a core Odoo record that was removed "
        "or renamed in the target Odoo version, causing ParseError: Cannot update missing record."
    ),
    suggestion="Remove or retarget the <record> update to a valid target Odoo XMLID.",
    observation_kinds=("XML_RECORD_UPDATE_EXT",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_XMLID_ABSENT_CERTAIN),
    evaluator_id="xml_record_update_missing",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_015_xml_record_update_missing/before/views/menu.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_015_xml_record_update_missing/after/views/menu.xml",),
)


def _eval_xml_menuitem_ref_missing(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match <menuitem parent/action='mod.xmlid'> when target core XMLID is absent from target_index."""
    if observation.kind != "XML_MENUITEM_EXT_REF" or target_index is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_MENUITEM_EXT_REF observation or target index unavailable.")
    if not target_index.metadata.community_root:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target index community root unavailable.")
    data = observation.data or {}
    xmlid = str(data.get("xmlid") or "").strip()
    target_module = str(data.get("target_module") or "").strip()
    attr_name = str(data.get("attr") or "parent").strip()
    if not xmlid or not target_module:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Missing xmlid or target_module.")
    if xmlid in (context.get("project_xmlids") or ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"XMLID '{xmlid}' is defined in project addons.")
    module_prefix = f"{target_module}."
    if not any(k.startswith(module_prefix) for k in target_index.data.xmlids):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Target module '{target_module}' is not in target XMLID index.")
    if target_index.has_xmlid(xmlid):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Target XMLID '{xmlid}' exists in target index.")
    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"<menuitem {attr_name}='{xmlid}'> references an external XMLID absent in Odoo {target_version} module '{target_module}'.",
        target_context={"attr": attr_name, "xmlid": xmlid, "target_module": target_module, "menu_id": data.get("menu_id")},
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"<menuitem {attr_name}='{xmlid}'> references external XMLID '{xmlid}'.",
                details=dict(data),
            ),
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.TARGET_XMLID_ABSENT_CERTAIN,
                reason=f"Target XMLID '{xmlid}' is absent from indexed module '{target_module}'.",
                details={"xmlid": xmlid, "target_module": target_module},
            ),
        ),
    )


XML19_MENUITEM_REF_MISSING = RuleDefinition(
    rule_id="XML19-MENUITEM-REF-MISSING-001",
    title="XML menuitem references an external XMLID absent in target Odoo version",
    explanation=(
        "A <menuitem parent='...' or action='...'> references a core Odoo XMLID that was removed "
        "or restructured in the target Odoo version, causing ParseError: External ID not found."
    ),
    suggestion="Retarget the <menuitem> parent or action attribute to a valid target Odoo XMLID.",
    observation_kinds=("XML_MENUITEM_EXT_REF",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_XMLID_ABSENT_CERTAIN),
    evaluator_id="xml_menuitem_ref_missing",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_020_xml_menuitem_ref_missing/before/views/menu.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_020_xml_menuitem_ref_missing/after/views/menu.xml",),
)


def _eval_xml_act_window_shortcut(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match deprecated <act_window/> XML shortcut tag observations."""
    if observation.kind != "XML_ACT_WINDOW_SHORTCUT":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_ACT_WINDOW_SHORTCUT observation.")
    data = observation.data or {}
    xmlid = data.get("id") or ""
    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Deprecated <act_window id='{xmlid}'/> XML shortcut tag is invalid in Odoo {target_version} RelaxNG schema.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Found deprecated <act_window/> element '{xmlid}'.",
                details=dict(data),
            ),
        ),
    )


XML19_ACT_WINDOW_SHORTCUT = RuleDefinition(
    rule_id="XML19-ACT-WINDOW-SHORTCUT-001",
    title="Deprecated <act_window> XML shortcut tag removed in Odoo 17+",
    explanation=(
        "The <act_window/> XML shortcut element was removed from Odoo 17+'s RelaxNG import schema, "
        "causing schema validation errors during XML loading."
    ),
    suggestion=(
        "Convert <act_window/> to <record id='...' model='ir.actions.act_window'> with explicit "
        "<field name='...'/> elements (mapping binding_model to binding_model_id ref)."
    ),
    observation_kinds=("XML_ACT_WINDOW_SHORTCUT",),
    packs=("16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_act_window_shortcut",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_016_xml_act_window_shortcut/before/views/action.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_016_xml_act_window_shortcut/after/views/action.xml",),
)


def _eval_xml_product_type_storable(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML <field domain='...'> referencing ('type', '=', 'product') on proven product fields."""
    if observation.kind != "XML_FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD observation.")
    data = observation.data or {}
    domain_str = str(data.get("domain") or "").strip()
    if not domain_str or "product" not in domain_str or "type" not in domain_str:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No product type domain on XML field.")

    obs_ctx = observation.context or {}
    field_name = str(data.get("name") or "")
    view_model = _resolve_effective_xml_view_model(obs_ctx, context, target_index)
    comodel: str | None = None
    project_comodels = context.get("project_field_comodels") or {}
    if view_model and field_name:
        comodel = project_comodels.get((view_model, field_name))
        if comodel is None and target_index is not None:
            exists, _, defs = target_index.model_has_field(view_model, field_name)
            comodels = {d.comodel for d in defs if d.comodel}
            if exists and len(comodels) == 1:
                comodel = str(next(iter(comodels)))
    if comodel is None:
        if field_name == "product_id":
            comodel = "product.product"
        elif field_name == "product_tmpl_id":
            comodel = "product.template"

    try:
        expr = ast.parse(domain_str, mode="eval").body
    except SyntaxError:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Domain string is not parseable.")

    matched = False
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Tuple) and len(sub.elts) == 3:
            f_node, op_node, v_node = sub.elts
            if (
                isinstance(f_node, ast.Constant)
                and isinstance(f_node.value, str)
                and isinstance(op_node, ast.Constant)
                and op_node.value in {"=", "!="}
                and isinstance(v_node, ast.Constant)
                and v_node.value == "product"
            ):
                f_path = f_node.value
                if (f_path == "type" and comodel in {"product.product", "product.template"}) or f_path in {
                    "product_id.type",
                    "product_tmpl_id.type",
                }:
                    matched = True
                    break

    if not matched:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No proven product type=='product' leaf in XML domain.")

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="In Odoo 18/19, XML product domain ('type', '=', 'product') was replaced by ('is_storable', '=', True).",
        target_context={
            "field_name": field_name,
            "comodel": comodel,
            "domain": domain_str,
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"XML <field name='{field_name}' domain='...'> uses deprecated product type='product'.",
                details={"field": field_name, "comodel": comodel, "domain": domain_str},
            ),
        ),
    )


XML19_PRODUCT_TYPE_STORABLE = RuleDefinition(
    rule_id="XML19-PRODUCT-TYPE-STORABLE-001",
    title="XML domain ('type', '=', 'product') replaced by ('is_storable', '=', True) in Odoo 18-19",
    explanation=(
        "In Odoo 18 and 19, 'product' was removed from product.template.type in favor of 'is_storable'; "
        "XML field domains checking ('type', '=', 'product') always return empty."
    ),
    suggestion="Replace ('type', '=', 'product') with ('is_storable', '=', True) in XML field domains.",
    observation_kinds=("XML_FIELD",),
    packs=("17_to_18", "18_to_19", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_product_type_storable",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_016_xml_act_window_shortcut/before/views/action.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_016_xml_act_window_shortcut/after/views/action.xml",),
)


def _resolve_field_comodel(
    model_name: str | None,
    field_name: str,
    context: dict[str, Any],
    target_index: Any = None,
) -> str | None:
    """Resolve comodel for (model_name, field_name) from project observations or target index."""
    if not model_name or not field_name:
        return None
    project_comodels = context.get("project_field_comodels") or {}
    comodel = project_comodels.get((model_name, field_name))
    if comodel:
        return str(comodel)
    if target_index is not None:
        exists, _, defs = target_index.model_has_field(model_name, field_name)
        comodels = {d.comodel for d in defs if d.comodel}
        if exists and len(comodels) == 1:
            return str(next(iter(comodels)))
    return None


def _eval_xml_account_company_ids(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect XML <field domain='...'> filtering account.account by removed 'company_id' in Odoo 18+."""
    if observation.kind != "XML_FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD observation.")
    data = observation.data or {}
    domain_str = str(data.get("domain") or "").strip()
    if not domain_str or "company_id" not in domain_str:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No company_id domain on XML field.")

    if target_index is not None:
        has_company_id, _, _ = target_index.model_has_field("account.account", "company_id")
        if has_company_id:
            return RuleEvaluationResult(
                state=EvaluationState.NO_MATCH,
                reason="account.account still defines company_id in target schema.",
            )
        if target_index.data.models.get("account.account"):
            has_company_ids, _, _ = target_index.model_has_field("account.account", "company_ids")
            if not has_company_ids:
                return RuleEvaluationResult(
                    state=EvaluationState.NO_MATCH,
                    reason="Target account.account does not expose company_ids.",
                )

    obs_ctx = observation.context or {}
    field_name = str(data.get("name") or "")
    view_model = _resolve_effective_xml_view_model(obs_ctx, context, target_index)
    comodel = _resolve_field_comodel(view_model, field_name, context, target_index)
    if not comodel:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target comodel of XML field could not be proven.")

    try:
        expr = ast.parse(domain_str, mode="eval").body
    except SyntaxError:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Domain string is not parseable.")

    matched_paths: set[str] = set()
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Tuple) and len(sub.elts) == 3:
            f_node = sub.elts[0]
            if not (isinstance(f_node, ast.Constant) and isinstance(f_node.value, str)):
                continue
            f_path = f_node.value
            if f_path == "company_id" and comodel == "account.account":
                matched_paths.add(f_path)
            elif f_path.endswith(".company_id"):
                segments = f_path.split(".")[:-1]
                cur_model: str | None = comodel
                for seg in segments:
                    cur_model = _resolve_field_comodel(cur_model, seg, context, target_index)
                    if not cur_model:
                        break
                if cur_model == "account.account":
                    matched_paths.add(f_path)

    if not matched_paths:
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="No proven account.account company_id leaf in XML domain.",
        )

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="In Odoo 18+, account.account.company_id was replaced by company_ids (Many2many); update XML field domain.",
        target_context={
            "field_name": field_name,
            "comodel": comodel,
            "domain": domain_str,
            "paths": sorted(matched_paths),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"XML <field name='{field_name}' domain='...'> references removed account.account.company_id.",
                details={"field": field_name, "comodel": comodel, "paths": sorted(matched_paths)},
            ),
        ),
    )


XML18_ACCOUNT_COMPANY_IDS = RuleDefinition(
    rule_id="XML18-ACCOUNT-COMPANY-IDS-001",
    title="XML domain references removed account.account.company_id in Odoo 18+",
    explanation=(
        "In Odoo 18 and 19, account.account.company_id was replaced by the Many2many field company_ids; "
        "XML field domains checking ('company_id', ...) on account.account fail view validation with ParseError."
    ),
    suggestion="Replace 'company_id' with 'company_ids' in account.account XML field domains.",
    observation_kinds=("XML_FIELD",),
    packs=("17_to_18", "18_to_19", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_account_company_ids",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_018_xml_account_company_ids/before/views/res_config_settings_views.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_018_xml_account_company_ids/after/views/res_config_settings_views.xml",),
)


def _eval_xml_account_deprecated_domain(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect XML <field domain='...'> filtering account.account by removed 'deprecated' in Odoo 19+."""
    if observation.kind != "XML_FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD observation.")
    data = observation.data or {}
    domain_str = str(data.get("domain") or "").strip()
    if not domain_str or "deprecated" not in domain_str:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No deprecated domain on XML field.")

    if target_index is not None:
        has_deprecated, _, _ = target_index.model_has_field("account.account", "deprecated")
        if has_deprecated:
            return RuleEvaluationResult(
                state=EvaluationState.NO_MATCH,
                reason="account.account still defines deprecated in target schema.",
            )
        if target_index.data.models.get("account.account"):
            has_active, _, _ = target_index.model_has_field("account.account", "active")
            if not has_active:
                return RuleEvaluationResult(
                    state=EvaluationState.NO_MATCH,
                    reason="Target account.account does not expose active.",
                )

    obs_ctx = observation.context or {}
    field_name = str(data.get("name") or "")
    view_model = _resolve_effective_xml_view_model(obs_ctx, context, target_index)
    comodel = _resolve_field_comodel(view_model, field_name, context, target_index)
    if not comodel:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target comodel of XML field could not be proven.")

    try:
        expr = ast.parse(domain_str, mode="eval").body
    except SyntaxError:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Domain string is not parseable.")

    matched_paths: set[str] = set()
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Tuple) and len(sub.elts) == 3:
            f_node, op_node, v_node = sub.elts
            if not (
                isinstance(f_node, ast.Constant)
                and isinstance(f_node.value, str)
                and isinstance(op_node, ast.Constant)
                and op_node.value in {"=", "!="}
                and isinstance(v_node, ast.Constant)
                and isinstance(v_node.value, bool)
            ):
                continue
            f_path = f_node.value
            if f_path == "deprecated" and comodel == "account.account":
                matched_paths.add(f_path)
            elif f_path.endswith(".deprecated"):
                cur_model: str | None = comodel
                for seg in f_path.split(".")[:-1]:
                    cur_model = _resolve_field_comodel(cur_model, seg, context, target_index)
                    if not cur_model:
                        break
                if cur_model == "account.account":
                    matched_paths.add(f_path)

    if not matched_paths:
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="No proven account.account deprecated boolean leaf in XML domain.",
        )

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="In Odoo 19+, account.account.deprecated was replaced by active (active = not deprecated).",
        target_context={
            "field_name": field_name,
            "comodel": comodel,
            "domain": domain_str,
            "paths": sorted(matched_paths),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"XML <field name='{field_name}' domain='...'> references removed account.account.deprecated.",
                details={"field": field_name, "comodel": comodel, "paths": sorted(matched_paths)},
            ),
        ),
    )


XML19_ACCOUNT_DEPRECATED_DOMAIN = RuleDefinition(
    rule_id="XML19-ACCOUNT-DEPRECATED-DOMAIN-001",
    title="XML domain references removed account.account.deprecated in Odoo 19+",
    explanation=(
        "In Odoo 19, account.account.deprecated was replaced by the inverted boolean field active; "
        "XML field domains checking ('deprecated', '=', False/True) fail view validation with ParseError."
    ),
    suggestion="Replace ('deprecated', '=', False/True) with ('active', '=', True/False) in account.account XML field domains.",
    observation_kinds=("XML_FIELD",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_account_deprecated_domain",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_021_xml_account_deprecated_domain/before/views/res_config_settings_views.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_021_xml_account_deprecated_domain/after/views/res_config_settings_views.xml",),
)


def _eval_xml_legacy_openerp_root(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match legacy <openerp> root XML elements."""
    if observation.kind != "LEGACY_OPENERP_ROOT":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a LEGACY_OPENERP_ROOT observation.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="XML data/view file uses obsolete '<openerp>' root element instead of '<odoo>'.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Root XML tag is '<openerp>'.",
                details={"tag": "openerp"},
            ),
        ),
    )


XML16_LEGACY_OPENERP_ROOT = RuleDefinition(
    rule_id="XML16-LEGACY-OPENERP-ROOT-001",
    title="Obsolete <openerp> XML root tag (replace with <odoo>)",
    explanation=(
        "Legacy '<openerp>' root tags in XML data and view files are obsolete; modern Odoo versions (17–19) "
        "standardize on '<odoo>' as the root tag."
    ),
    suggestion="Replace the root '<openerp>' and '</openerp>' tags with '<odoo>' and '</odoo>'.",
    observation_kinds=("LEGACY_OPENERP_ROOT",),
    packs=("common", "14_to_15", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME, Scope.DEMO),
    impact=Impact.DEPRECATION,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_legacy_openerp_root",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_openerp_root.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)
