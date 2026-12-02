"""Domain-grouped migration rules and evaluators (xml_views)."""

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
    get_direct_renamed_fields,
    get_model_renames,
    remap_field_path,
    _resolve_visible_dependencies,
    _compose_project_view_arch,
)


XML19_DESCRIPTION_XML_DECLARATION = RuleDefinition(
    rule_id="XML19-DESCRIPTION-XML-DECLARATION-001",
    title="XML encoding declaration in module description HTML",
    explanation=(
        "Odoo parses static/description/index.html as Unicode HTML; an XML encoding declaration "
        "is rejected by lxml in that input mode."
    ),
    suggestion="Remove the XML encoding declaration from static/description/index.html.",
    observation_kinds=("DESCRIPTION_XML_DECLARATION",),
    packs=("common", "16_to_17", "17_to_18", "18_to_19", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=19,
    to_min=17,
    to_max=19,
    scopes=(Scope.DESCRIPTION,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="source_observation",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/html_description_xml_declaration.html",),
    negative_fixtures=("tests/fixtures/negative/html_description_without_xml_declaration.html",),
)


def _eval_stock_valuation_layer_view(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_RECORD targeting removed model stock.valuation.layer."""
    if observation.kind != "XML_RECORD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_RECORD observation.")
    ctx = observation.context or {}
    data = observation.data or {}
    view_model = ctx.get("view_model") or ""
    record_model = data.get("model") or ctx.get("record_model") or ""
    parent_xmlid = ctx.get("parent_xmlid") or ""

    is_svl = False
    if view_model == "stock.valuation.layer" or record_model == "stock.valuation.layer":
        is_svl = True
    elif "stock_valuation_layer" in parent_xmlid and record_model == "ir.ui.view":
        is_svl = True

    if is_svl:
        if target_index is None:
            return RuleEvaluationResult(
                state=EvaluationState.INSUFFICIENT_EVIDENCE,
                reason="Target source index unavailable; view target model absence cannot be confirmed.",
            )
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="XML record targets or inherits removed model 'stock.valuation.layer' in Odoo 19.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="XML record references removed stock.valuation.layer.",
                    details={"record_id": data.get("id"), "view_model": view_model, "parent_xmlid": parent_xmlid},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Does not reference stock.valuation.layer.")


XML19_VIEW_STOCK_VALUATION_LAYER = RuleDefinition(
    rule_id="XML19-VIEW-STOCK-VALUATION-LAYER-001",
    title="Obsolete view targeting removed model 'stock.valuation.layer' in Odoo 19",
    explanation=(
        "An ir.ui.view record targets or inherits a view for 'stock.valuation.layer', "
        "which was removed in Odoo 19, causing XML view loading errors."
    ),
    suggestion="Neutralize the obsolete stock.valuation.layer view record.",
    observation_kinds=("XML_RECORD",),
    packs=("common", "target_19", "18_to_19"),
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
    evaluator_id="stock_valuation_layer_view",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_stock_valuation_layer.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_xml_uom_category_field(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_FIELD observations referencing product_uom_category_id or category_id domain."""
    if observation.kind != "XML_FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD observation.")
    data = observation.data or {}
    name = data.get("name") or ""
    domain = data.get("domain") or ""

    is_match = False
    match_reason = ""
    if name == "product_uom_category_id":
        is_match = True
        match_reason = "XML field 'product_uom_category_id' references obsolete model field removed in Odoo 19."
    elif "category_id" in domain and ("uom" in name.lower() or "qty" in name.lower() or name == "product_uom_id"):
        is_match = True
        match_reason = f"XML field '{name}' domain references removed 'category_id' on uom.uom."

    if is_match:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=match_reason,
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=match_reason,
                    details={"name": name, "domain": domain},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="XML field does not reference obsolete uom.category.")


XML19_VIEW_UOM_CATEGORY = RuleDefinition(
    rule_id="XML19-VIEW-UOM-CATEGORY-001",
    title="Obsolete view field referencing removed product_uom_category_id or category_id domain in Odoo 19",
    explanation=(
        "In Odoo 19, 'uom.category' was removed. Views referencing '<field name=\"product_uom_category_id\"/>' "
        "or using domain='[(\"category_id\", ...)]' fail during view validation because the field and category_id do not exist."
    ),
    suggestion="Remove the obsolete product_uom_category_id field and category_id domain from the view.",
    observation_kinds=("XML_FIELD",),
    packs=("common", "target_19", "18_to_19"),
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
    evaluator_id="xml_uom_category_field",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_uom_category.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_xml_missing_field(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Report XML fields absent from complete target models, excluding custom fields."""
    if observation.kind != "XML_FIELD" or target_index is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML field or target index is unavailable.")
    obs_context = observation.context or {}
    model_name = _resolve_effective_xml_view_model(obs_context, context, target_index)
    field_name = (observation.data or {}).get("name")
    record_model = obs_context.get("record_model")
    is_view_arch_field = record_model == "ir.ui.view" and bool(obs_context.get("view_arch"))
    is_data_record_field = bool(record_model) and record_model != "ir.ui.view" and not obs_context.get("view_arch")
    if is_view_arch_field:
        resolved_model = model_name
    elif is_data_record_field:
        if not target_index.metadata.core_models_indexed:
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Core model inventory is not proven complete for data-record validation.")
        resolved_model = record_model
    else:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Record/view model or field name is not proven.")
    if not resolved_model or not field_name:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Record/view model or field name is not proven.")
    if field_name in _MAGIC_ORM_FIELDS:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field is a standard Odoo magic ORM field.")
    project_fields = context.get("project_fields") or {}
    if field_name in project_fields.get(resolved_model, ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field is defined by the custom project.")
    target_version = int(context.get("target_version", 19))
    if (is_view_arch_field or is_data_record_field) and (resolved_model, field_name) in get_direct_renamed_fields(target_version):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Handled by XML19-VIEW-FIELD-RENAME-001.")
    if target_index.check_model_coverage().value != "complete_for_query" or not target_index.metadata.community_root:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target model coverage is incomplete.")
    if resolved_model not in target_index.data.fields:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target field inventory for this model is unavailable.")
    exists, certainty, definitions = target_index.model_has_field(resolved_model, field_name)
    if exists or certainty is InheritanceCertainty.UNKNOWN:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target field is present or unresolved.")
    providers = sorted({item.location.module for item in target_index.model_providers(resolved_model)})
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"XML field '{field_name}' is absent from target model '{resolved_model}'.",
        target_context={
            "model": resolved_model,
            "field": field_name,
            "classification": "removed_or_missing_target_field",
            "target_providers": providers,
            "target_provider": providers[0] if len(providers) == 1 else None,
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=("A nested field was found in a resolved view architecture."
                        if is_view_arch_field else "A field was found on an XML data record."),
                details={"model": resolved_model, "field": field_name, "record_model": record_model, "view_arch": bool(obs_context.get("view_arch"))},
            ),
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.TARGET_FIELD_ABSENT_CERTAIN,
                reason="Complete target index confirms the XML field is absent.",
                details={"model": resolved_model, "field": field_name, "providers": providers},
            ),
        ),
    )


XML19_VIEW_FIELD_MISSING = RuleDefinition(
    rule_id="XML19-VIEW-FIELD-MISSING-001",
    title="View references a field absent from the target Odoo model",
    explanation=(
        "A nested field in an inherited view is not present on the resolved target Odoo model. "
        "Custom project fields are excluded when they are indexed from the project source."
    ),
    suggestion="Review the target model/view architecture and replace or remove the field manually; no automatic deletion is performed.",
    observation_kinds=("XML_FIELD",),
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
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_FIELD_ABSENT_CERTAIN),
    evaluator_id="xml_missing_field",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_missing_target_field.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_tree_view_node(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match VIEW_NODE observations where tag='tree' inside an Odoo view architecture."""
    if observation.kind != "VIEW_NODE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a VIEW_NODE observation.")

    tag = (observation.data or {}).get("tag", "")
    if tag != "tree":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Tag is '{tag}', not 'tree'.")

    # Structurally confirm it is an Odoo view architecture node (ir.ui.view)
    ctx = observation.context or {}
    is_view = ctx.get("record_model") == "ir.ui.view" or bool(ctx.get("view_xmlid"))
    if not is_view:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside an ir.ui.view record.")

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="<tree> view architecture element should be <list> in Odoo 18+.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="VIEW_NODE with tag='tree' inside view architecture.",
                details={"tag": "tree", "view_xmlid": ctx.get("view_xmlid")},
            ),
        ),
    )


XML18_TREE_TO_LIST = RuleDefinition(
    rule_id="XML18-VIEW-TREE-LIST-001",
    title="Legacy <tree> view element should be <list>",
    explanation=(
        "Since Odoo 17/18, <tree> in view architectures was renamed to <list>. "
        "Odoo 19 views exclusively use <list>."
    ),
    suggestion="Rename the <tree> element to <list> in view architecture definitions.",
    observation_kinds=("VIEW_NODE",),
    packs=("17_to_18", "target_18", "target_19"),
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
    evaluator_id="tree_view_node",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_tree_view.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_list_view.xml",
        "tests/fixtures/negative/xml_qweb_tree_literal.xml",
    ),
)


def _eval_legacy_attrs(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_FIELD or XML_ELEMENT observations with non-empty 'attrs' attribute."""
    if observation.kind not in ("XML_FIELD", "XML_ELEMENT"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD or XML_ELEMENT observation.")

    attrs = (observation.data or {}).get("attrs")
    states = (observation.data or {}).get("states")
    if attrs:
        tag = (observation.data or {}).get("tag", "element")
        can_auto_fix = False
        if not states:
            try:
                attrs_dict = ast.literal_eval(str(attrs).strip())
                if isinstance(attrs_dict, dict) and attrs_dict:
                    from odoo_migrator.migration_knowledge.remaps_v19 import (
                        ALLOWED_ATTR_KEYS as _ALLOWED_ATTR_KEYS,
                        convert_domain_to_expr as _convert_domain_to_expr,
                    )
                    if all(k in _ALLOWED_ATTR_KEYS for k in attrs_dict):
                        exprs = [_convert_domain_to_expr(v) for v in attrs_dict.values()]
                        if all(e is not None for e in exprs):
                            can_auto_fix = True
            except Exception:
                can_auto_fix = False

        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Legacy 'attrs' attribute on view {tag} element.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"{observation.kind} with attrs='{attrs}'.",
                    details={"attrs": attrs, "tag": tag, "can_auto_fix": can_auto_fix},
                ),
            ),
            target_context={
                "fix_policy": FixPolicy.SAFE_AUTO if can_auto_fix else FixPolicy.MANUAL,
                "fix_risk": FixRisk.MECHANICAL if can_auto_fix else FixRisk.SEMANTIC,
                "remediation": (
                    "Migrate 'attrs' usage to inline domain attributes."
                    if can_auto_fix
                    else "Manual review required: 'attrs' expression is dynamic, malformed, or too complex for safe mechanical conversion."
                ),
            },
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No 'attrs' attribute.")


XML17_LEGACY_ATTRS = RuleDefinition(
    rule_id="XML17-VIEW-ATTRS-001",
    title="Legacy 'attrs' attribute in view definition",
    explanation=(
        "The 'attrs' attribute on view elements is a legacy pattern removed in Odoo 17. "
        "In Odoo 17+, use inline attributes (invisible, readonly, required) with domain expressions."
    ),
    suggestion="Migrate 'attrs' usage to inline domain attributes.",
    observation_kinds=("XML_FIELD", "XML_ELEMENT"),
    packs=("16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="legacy_attrs",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/xml_legacy_attrs.xml",
        "tests/fixtures/positive/xml_legacy_attrs_button.xml",
    ),
    negative_fixtures=(
        "tests/fixtures/negative/xml_no_attrs.xml",
        "tests/fixtures/negative/xml_inline_invisible.xml",
        "tests/fixtures/negative/xml_button_invisible.xml",
    ),
)


def _eval_legacy_states(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_FIELD or XML_ELEMENT observations with non-empty 'states' attribute."""
    if observation.kind not in ("XML_FIELD", "XML_ELEMENT"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD or XML_ELEMENT observation.")

    states = (observation.data or {}).get("states")
    attrs = (observation.data or {}).get("attrs")
    invisible = (observation.data or {}).get("invisible")
    if states:
        tag = (observation.data or {}).get("tag", "element")
        can_auto_fix = False
        if not attrs and not invisible:
            from odoo_migrator.migration_knowledge.remaps_v19 import VALID_IDENTIFIER as _VALID_IDENTIFIER
            states_list = [s.strip() for s in str(states).split(",") if s.strip()]
            can_auto_fix = bool(states_list and all(_VALID_IDENTIFIER.match(s) for s in states_list))

        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Legacy 'states' attribute on view {tag} element.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"{observation.kind} with states='{states}'.",
                    details={"states": states, "tag": tag, "can_auto_fix": can_auto_fix},
                ),
            ),
            target_context={
                "fix_policy": FixPolicy.SAFE_AUTO if can_auto_fix else FixPolicy.MANUAL,
                "fix_risk": FixRisk.MECHANICAL if can_auto_fix else FixRisk.SEMANTIC,
                "remediation": (
                    "Migrate 'states' attribute to inline 'invisible' domain expression."
                    if can_auto_fix
                    else "Manual review required: 'states' attribute contains invalid tokens or requires manual merge."
                ),
            },
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No 'states' attribute.")


XML17_LEGACY_STATES = RuleDefinition(
    rule_id="XML17-VIEW-STATES-001",
    title="Legacy 'states' attribute in view definition",
    explanation=(
        "The 'states' attribute on view elements is a legacy visibility pattern removed in Odoo 17. "
        "In Odoo 17+, use inline 'invisible' with a domain expression instead."
    ),
    suggestion="Migrate 'states' to inline invisible expressions (e.g. invisible=\"state not in ('draft',)\").",
    observation_kinds=("XML_FIELD", "XML_ELEMENT"),
    packs=("16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="legacy_states",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/xml_legacy_states.xml",
        "tests/fixtures/positive/xml_legacy_states_button.xml",
    ),
    negative_fixtures=(
        "tests/fixtures/negative/xml_no_states.xml",
        "tests/fixtures/negative/xml_invisible_domain.xml",
        "tests/fixtures/negative/xml_button_invisible.xml",
    ),
)


def _eval_view_inherit_missing(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match VIEW_INHERIT_ID observations where the parent XML ID is confirmed absent."""
    if observation.kind != "VIEW_INHERIT_ID":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a VIEW_INHERIT_ID observation.")

    parent_xmlid = str((observation.data or {}).get("parent_xmlid") or "").strip()
    if not parent_xmlid:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No parent_xmlid specified.")

    if "." not in parent_xmlid and observation.module:
        parent_xmlid = f"{observation.module}.{parent_xmlid}"

    if parent_xmlid.startswith("account_reports.search_template") or parent_xmlid in (
        "account_reports.filter_info_template",
        "account_reports.main_template",
        "account_reports.line_template",
    ):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized rule XML19-ACCOUNT-REPORTS-TEMPLATE-001.",
        )

    from odoo_migrator.migration_knowledge.versioned_knowledge import get_view_inherit_remaps
    target_version = int(context.get("target_version", 19))
    mapped_view = get_view_inherit_remaps(target_version).get(parent_xmlid)
    if mapped_view and (target_index is None or not target_index.has_xmlid(parent_xmlid)):
        new_mod = mapped_view.split(".", 1)[0] if "." in mapped_view else ""
        can_auto_remap = (
            target_index is None
            or not target_index.has_module(new_mod)
            or not bool(getattr(target_index.data, "xmlids", None))
            or target_index.has_xmlid(mapped_view)
        )
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Inherited view references renamed parent XML ID '{parent_xmlid}' -> '{mapped_view}'.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"View inherits from '{parent_xmlid}'.",
                    details={"parent_xmlid": parent_xmlid, "mapped_view": mapped_view},
                ),
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.TARGET_XMLID_ABSENT_CERTAIN,
                    reason=f"Parent XML ID '{parent_xmlid}' was renamed to '{mapped_view}' in Odoo {target_version}.",
                    details={"xmlid": parent_xmlid, "mapped_view": mapped_view},
                ),
            ),
            target_context={
                "fix_policy": FixPolicy.SAFE_AUTO if can_auto_remap else FixPolicy.MANUAL,
                "fix_risk": FixRisk.MECHANICAL if can_auto_remap else FixRisk.SEMANTIC,
            },
        )

    res = resolve_target_xmlid_absent_certain(
        rule,
        observation,
        target_index,
        {**context, "xmlid": parent_xmlid},
    )
    if res.state is EvidenceState.SATISFIED:
        can_auto_remap = bool(mapped_view and (target_index is None or target_index.has_xmlid(mapped_view)))
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Inherited view references missing parent XML ID '{parent_xmlid}'.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"View inherits from '{parent_xmlid}'.",
                    details={"parent_xmlid": parent_xmlid},
                ),
                res,
            ),
            target_context={
                "fix_policy": FixPolicy.SAFE_AUTO if can_auto_remap else FixPolicy.MANUAL,
                "fix_risk": FixRisk.MECHANICAL if can_auto_remap else FixRisk.SEMANTIC,
            },
        )
    if res.state is EvidenceState.UNKNOWN:
        return RuleEvaluationResult(
            state=EvaluationState.INSUFFICIENT_EVIDENCE,
            reason=res.reason,
            evidence=(res,),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=res.reason)


XML19_VIEW_INHERIT_MISSING = RuleDefinition(
    rule_id="XML19-VIEW-INHERIT-MISSING-001",
    title="Inherited view references missing parent XML ID",
    explanation=(
        "An ir.ui.view record references an inherit_id XML ID that is absent from both "
        "the complete target Odoo source index and the custom project addons."
    ),
    suggestion="Update inherit_id to the renamed or replacement view XML ID in the target Odoo version.",
    observation_kinds=("VIEW_INHERIT_ID",),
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
        EvidenceRequirement.TARGET_XMLID_ABSENT_CERTAIN,
    ),
    evaluator_id="view_inherit_missing",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/xml_view_inherit_missing.xml",
        "tests/fixtures/positive/xml_record_ref_hr_payroll_menu.xml",
    ),
    negative_fixtures=(
        "tests/fixtures/negative/xml_view_inherit_valid.xml",
        "tests/fixtures/negative/xml_list_view.xml",
    ),
)


def _eval_view_xpath_broken(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XPATH observations that fail to match any node in a resolved primary parent view architecture."""
    if observation.kind != "XPATH":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XPATH observation.")

    selector = str((observation.data or {}).get("selector") or "").strip()
    obs_ctx = observation.context or {}
    parent_xmlid = str(obs_ctx.get("parent_xmlid") or obs_ctx.get("inherit_id") or "").strip()
    if not selector or not parent_xmlid:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Missing selector or inherit_id context.")

    if "." not in parent_xmlid and observation.module:
        parent_xmlid = f"{observation.module}.{parent_xmlid}"

    # Defer stock.view_picking_form inline move form XPath to XML19-PICKING-INLINE-MOVE-FORM-001
    if parent_xmlid == "stock.view_picking_form" and re.search(r"move_ids(?:_without_package)?/form\b", selector):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized rule XML19-PICKING-INLINE-MOVE-FORM-001.",
        )

    # Defer module-specific res.config.settings legacy XPaths to XML19-RES-CONFIG-SETTINGS-001
    if parent_xmlid != "base.res_config_settings_view_form" and "res_config_settings" in parent_xmlid and "//div" in selector:
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized rule XML19-RES-CONFIG-SETTINGS-001.",
        )

    target_version = int(context.get("target_version", 19))

    # In Odoo 18/19, <tree> is completely replaced by <list> in all ir.ui.view architectures
    if (
        target_version >= 18
        and not obs_ctx.get("qweb_template")
        and obs_ctx.get("record_model") == "ir.ui.view"
        and re.search(r"(^|/)tree(?=$|/|\[)", selector)
    ):
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"XPath '{selector}' uses legacy 'tree' view node step in '{parent_xmlid}' (replaced by 'list' in Odoo 18/19).",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"XPath '{selector}' targets legacy <tree> step in '{parent_xmlid}'.",
                    details={"selector": selector, "parent_xmlid": parent_xmlid},
                ),
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.DIRECT_PARENT_VIEW_AVAILABLE,
                    reason="Odoo 18/19 view architectures replace all <tree> view tags with <list>.",
                    details={"parent_xmlid": parent_xmlid},
                ),
            ),
            target_context={
                "fix_policy": FixPolicy.SAFE_AUTO,
                "fix_risk": FixRisk.MECHANICAL,
            },
        )

    # A qualified action XMLID is intentionally namespace-safe in a custom
    # inherited view; do not classify it as a broken XPath merely because the
    # target module's own source uses the shorter same-module spelling.
    if "." in parent_xmlid:
        parent_module = parent_xmlid.split(".", 1)[0]
        if re.search(rf"%\({re.escape(parent_module)}\.[^)]+\)d", selector):
            return RuleEvaluationResult(
                state=EvaluationState.NO_MATCH,
                reason="Qualified parent-module action XMLID is valid and must not be normalized back to an unqualified reference.",
            )

    res = resolve_direct_parent_view_available(
        rule,
        observation,
        target_index,
        {**context, "parent_xmlid": parent_xmlid},
    )
    if res.state is EvidenceState.UNKNOWN:
        return RuleEvaluationResult(
            state=EvaluationState.INSUFFICIENT_EVIDENCE,
            reason=res.reason,
            evidence=(res,),
        )
    if res.state is not EvidenceState.SATISFIED:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=res.reason)

    # Retrieve parent view architecture
    arch_str = ""
    parent_inherit_id = None
    if target_index is not None:
        view_info = target_index.get_view(parent_xmlid)
        if view_info is not None:
            arch_str = getattr(view_info, "arch", "") or ""
            parent_inherit_id = getattr(view_info, "inherit_id", None)
    if not arch_str:
        project_views = context.get("project_views") or {}
        pv = project_views.get(parent_xmlid)
        if isinstance(pv, dict):
            arch_str = pv.get("arch", "") or ""
            parent_inherit_id = pv.get("inherit_id")

    if parent_inherit_id:
        composed_arch = _compose_project_view_arch(
            parent_xmlid,
            target_index,
            context.get("project_views") or {},
            selector=selector,
        )
        if composed_arch:
            arch_str = composed_arch
            parent_inherit_id = None

    if not arch_str or parent_inherit_id:
        return RuleEvaluationResult(
            state=EvaluationState.INSUFFICIENT_EVIDENCE,
            reason=f"Direct parent view '{parent_xmlid}' does not provide a standalone primary view arch.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.UNKNOWN,
                    requirement=EvidenceRequirement.DIRECT_PARENT_VIEW_AVAILABLE,
                    reason="Parent view arch is empty or is itself an extension view.",
                    details={"parent_xmlid": parent_xmlid},
                ),
            ),
        )

    try:
        parser = etree.XMLParser(recover=False)
        root = etree.fromstring(arch_str.encode("utf-8"), parser=parser)
        if root.tag in ("data", "xpath"):
            return RuleEvaluationResult(
                state=EvaluationState.INSUFFICIENT_EVIDENCE,
                reason=f"Parent view '{parent_xmlid}' root is <{root.tag}> delta arch.",
                evidence=(res,),
            )
        tree = etree.ElementTree(root)
        matched = tree.xpath(selector)
    except Exception as exc:
        return RuleEvaluationResult(
            state=EvaluationState.INSUFFICIENT_EVIDENCE,
            reason=f"Cannot statically evaluate XPath '{selector}' on '{parent_xmlid}': {exc}",
            evidence=(res,),
        )

    if isinstance(matched, list) and len(matched) == 0:
        m_field_sel = re.fullmatch(r"//field\[@name=['\"]([^'\"]+)['\"]\]", selector)
        if m_field_sel:
            target_field = m_field_sel.group(1)
            field_pat = re.compile(rf"<field\b[^>]*\bname\s*=\s*['\"]{re.escape(target_field)}['\"]")
            project_views = context.get("project_views") or {}
            project_deps_map = context.get("project_dependencies") or {}
            declared_deps = project_deps_map.get(observation.module) or ()
            for pv in project_views.values():
                if not isinstance(pv, dict):
                    continue
                if pv.get("inherit_id") == parent_xmlid and (
                    not declared_deps or pv.get("module") in declared_deps or pv.get("module") == observation.module
                ):
                    if field_pat.search(pv.get("arch") or ""):
                        return RuleEvaluationResult(
                            state=EvaluationState.NO_MATCH,
                            reason=f"Target field '{target_field}' is added by custom project view inheriting '{parent_xmlid}'.",
                        )
            if target_index is not None:
                visible_deps = _resolve_visible_dependencies(observation.module, declared_deps, target_index, context)
                for tv in target_index.data.views.values():
                    if tv.inherit_id == parent_xmlid and (not declared_deps or tv.location.module in visible_deps):
                        if field_pat.search(tv.arch or ""):
                            return RuleEvaluationResult(
                                state=EvaluationState.NO_MATCH,
                                reason=f"Target field '{target_field}' is added by extension view '{tv.xmlid}' inheriting '{parent_xmlid}'.",
                            )
        from odoo_migrator.migration_knowledge.versioned_knowledge import (
            candidate_xpath_replacements as _candidate_xpath_replacements,
        )
        can_auto_remap = False
        for cand_expr, cand_reason in _candidate_xpath_replacements(selector, parent_xmlid, target_version=target_version):
            try:
                cand_matched = tree.xpath(cand_expr)
                if isinstance(cand_matched, list) and len(cand_matched) >= 1:
                    if cand_reason.startswith("Simplify brittle container") and len(cand_matched) != 1:
                        continue
                    can_auto_remap = True
                    break
            except Exception:
                continue
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"XPath '{selector}' matches 0 nodes in direct parent view '{parent_xmlid}'.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"XPath '{selector}' targets parent view '{parent_xmlid}'.",
                    details={"selector": selector, "parent_xmlid": parent_xmlid},
                ),
                res,
            ),
            target_context={
                "fix_policy": FixPolicy.SAFE_AUTO if can_auto_remap else FixPolicy.MANUAL,
                "fix_risk": FixRisk.MECHANICAL if can_auto_remap else FixRisk.SEMANTIC,
            },
        )

    return RuleEvaluationResult(
        state=EvaluationState.NO_MATCH,
        reason=f"XPath '{selector}' matched nodes in '{parent_xmlid}'.",
    )


XML19_VIEW_XPATH_BROKEN = RuleDefinition(
    rule_id="XML19-VIEW-XPATH-BROKEN-001",
    title="View XPath selector matches zero nodes in direct parent view",
    explanation=(
        "An XPath expression in an inherited view fails to match any element in the resolved "
        "direct parent view architecture in the target Odoo version."
    ),
    suggestion="Update the XPath expression to match the updated target Odoo parent view structure.",
    observation_kinds=("XPATH",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(
        EvidenceRequirement.SOURCE_OBSERVATION,
        EvidenceRequirement.DIRECT_PARENT_VIEW_AVAILABLE,
    ),
    evaluator_id="view_xpath_broken",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/xml_view_xpath_broken.xml",
        "tests/fixtures/positive/xml_view_xpath_hr_contract_salary.xml",
    ),
    negative_fixtures=(
        "tests/fixtures/negative/xml_view_xpath_valid.xml",
        "tests/fixtures/negative/xml_list_view.xml",
    ),
)


def _eval_unqualified_view_action_ref(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match unqualified action interpolation in inherited-view XPath selectors."""
    if observation.kind != "XPATH" or target_index is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XPATH observation or target index is unavailable.")
    selector = str((observation.data or {}).get("selector") or "")
    parent_xmlid = str((observation.context or {}).get("parent_xmlid") or "").strip()
    if "." not in parent_xmlid or not selector:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Parent view module or XPath selector is unavailable.")
    parent_module = parent_xmlid.split(".", 1)[0]
    matches = re.findall(r"%\(([A-Za-z_][A-Za-z0-9_]*)\)d", selector)
    qualified = next((f"{parent_module}.{action_id}" for action_id in matches if target_index.has_xmlid(f"{parent_module}.{action_id}")), None)
    if not qualified:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No unqualified action XMLID was proven in the parent module.")
    action_id = qualified.split(".", 1)[1]
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Qualify action XMLID '{action_id}' with parent module '{parent_module}'.",
        target_context={"parent_module": parent_module, "action_id": action_id, "replacement": qualified},
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="The target index proves the action XMLID belongs to the inherited view's parent module.",
            details={"parent_xmlid": parent_xmlid, "action_xmlid": qualified},
        ),),
    )


XML19_VIEW_ACTION_REF_QUALIFY = RuleDefinition(
    rule_id="XML19-VIEW-ACTION-REF-QUALIFY-001",
    title="Qualify inherited-view action XMLID",
    explanation="Unqualified action interpolation in an inherited view is resolved against the custom module instead of the parent view module.",
    suggestion="Qualify the action interpolation with the parent view module, for example %(account.action_id)d.",
    observation_kinds=("XPATH",),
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
    evaluator_id="unqualified_view_action_ref",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_unqualified_view_action_ref.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_xpath_valid.xml",),
)


def _eval_core_qweb_override(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect custom addons redefining a target QWeb XMLID without inheritance."""
    if observation.kind != "QWEB_TEMPLATE" or target_index is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a QWeb template or target index is unavailable.")
    template_id = str((observation.data or {}).get("id") or "")
    inherit_id = (observation.data or {}).get("inherit_id")
    if not template_id or "." not in template_id or inherit_id:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Template is not a non-inherited qualified XMLID override.")
    owner_module = template_id.split(".", 1)[0]
    if owner_module == observation.module or not target_index.has_xmlid(template_id):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Template XMLID is not proven to override a target module XMLID.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Custom module '{observation.module}' redefines target QWeb XMLID '{template_id}' without inheritance.",
        target_context={"xmlid": template_id, "target_module": owner_module},
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="Target index contains the same QWeb XMLID and the custom template has no inherit_id.",
            details={"xmlid": template_id, "target_module": owner_module},
        ),),
    )


XML19_QWEB_CORE_XMLID_OVERRIDE = RuleDefinition(
    rule_id="XML19-QWEB-CORE-XMLID-OVERRIDE-001",
    title="Custom QWeb template overrides a core XMLID",
    explanation="A custom addon redefines a target QWeb XMLID without inherit_id, which can remove structural anchors expected by inherited views in the target Odoo version.",
    suggestion="Rename the custom template XMLID or migrate it to an inherited template while preserving the target template structure.",
    observation_kinds=("QWEB_TEMPLATE",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="core_qweb_override",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_qweb_core_override.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_xpath_valid.xml",),
)


def _eval_xml_act_view_mode_tree(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match ACT_WINDOW_VIEW_MODE observations containing 'tree' mode."""
    if observation.kind != "ACT_WINDOW_VIEW_MODE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ACT_WINDOW_VIEW_MODE observation.")

    value = str((observation.data or {}).get("value") or "")
    modes = (observation.data or {}).get("modes") or [m.strip() for m in value.split(",") if m.strip()]
    if "tree" in modes:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Action view_mode '{value}' uses legacy 'tree' mode instead of 'list'.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"ACT_WINDOW_VIEW_MODE has value '{value}'.",
                    details={"value": value, "modes": modes},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Does not contain 'tree' mode.")


XML18_ACT_VIEW_MODE_TREE = RuleDefinition(
    rule_id="XML18-ACT-VIEW-MODE-TREE-001",
    title="Legacy 'tree' mode in ir.actions.act_window view_mode field",
    explanation=(
        "Since Odoo 18, the 'tree' view mode in ir.actions.act_window was renamed to 'list'. "
        "In Odoo 19, actions specifying 'tree' in view_mode should use 'list'."
    ),
    suggestion="Replace 'tree' mode token with 'list' in <field name=\"view_mode\">.",
    observation_kinds=("ACT_WINDOW_VIEW_MODE",),
    packs=("17_to_18", "target_18", "target_19"),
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
    evaluator_id="xml_act_view_mode_tree",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_act_window_tree_mode.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_act_window_list_mode.xml",
        "tests/fixtures/negative/xml_list_view.xml",
    ),
)


def _eval_xml_view_type_tree(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match VIEW_TYPE_FIELD observations where value is 'tree'."""
    if observation.kind != "VIEW_TYPE_FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a VIEW_TYPE_FIELD observation.")

    val = str((observation.data or {}).get("value") or "").strip()
    if val != "tree":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Value is '{val}', not 'tree'.")

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="Legacy 'tree' value in ir.ui.view <field name='type'> should be 'list' in Odoo 18+.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="<field name='type'> specifies legacy 'tree' on ir.ui.view.",
                details={"value": val},
            ),
        ),
        target_context={
            "fix_policy": FixPolicy.SAFE_AUTO,
            "fix_risk": FixRisk.MECHANICAL,
        },
    )


XML18_VIEW_TYPE_TREE = RuleDefinition(
    rule_id="XML18-VIEW-TYPE-TREE-001",
    title="Legacy 'tree' value in ir.ui.view type field",
    explanation=(
        "Since Odoo 18, ir.ui.view field 'type' selection replaced 'tree' with 'list'. "
        "In Odoo 18+, setting <field name=\"type\">tree</field> raises ValueError."
    ),
    suggestion="Replace 'tree' with 'list' in <field name=\"type\"> on ir.ui.view.",
    observation_kinds=("VIEW_TYPE_FIELD",),
    packs=("17_to_18", "target_18", "target_19"),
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
    evaluator_id="xml_view_type_tree",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_type_tree.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_view_type_list.xml",
        "tests/fixtures/negative/xml_list_view.xml",
    ),
)


def _eval_xml_view_chatter(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match VIEW_CHATTER observations (<div class='oe_chatter'>)."""
    if observation.kind != "VIEW_CHATTER":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a VIEW_CHATTER observation.")

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="Legacy <div class='oe_chatter'> block should be replaced with <chatter/> in Odoo 18+.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Detected <div class='oe_chatter'> inside view architecture.",
                details=observation.data or {},
            ),
        ),
    )


XML18_VIEW_CHATTER = RuleDefinition(
    rule_id="XML18-VIEW-CHATTER-001",
    title="Legacy <div class='oe_chatter'> chatter block in form view",
    explanation=(
        "Since Odoo 18, the legacy <div class=\"oe_chatter\"> container with message_follower_ids, "
        "activity_ids, and message_ids was replaced by the concise <chatter/> tag."
    ),
    suggestion="Replace <div class=\"oe_chatter\">...</div> with <chatter/> when using standard chatter fields.",
    observation_kinds=("VIEW_CHATTER",),
    packs=("17_to_18", "target_18", "target_19"),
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
    evaluator_id="xml_view_chatter",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_chatter_div.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_view_chatter_tag.xml",
        "tests/fixtures/negative/xml_no_attrs.xml",
    ),
)


def _eval_xml_search_group(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match SEARCH_GROUP observations (<group> inside <search>)."""
    if observation.kind != "SEARCH_GROUP":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a SEARCH_GROUP observation.")

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="Legacy <group> wrapper inside <search> view architecture in Odoo 19.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Detected <group> inside <search> view.",
                details=observation.data or {},
            ),
        ),
    )


XML19_SEARCH_GROUP = RuleDefinition(
    rule_id="XML19-SEARCH-GROUP-001",
    title="Legacy <group> wrapper inside <search> view",
    explanation=(
        "In Odoo 19 search views, wrapping <filter> elements inside <group expand=\"...\" string=\"...\"> "
        "is deprecated/unsupported by the modern search view schema."
    ),
    suggestion="Remove unsupported expand and string attributes from <group> inside <search> views.",
    observation_kinds=("SEARCH_GROUP",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_search_group",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_search_group.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_search_no_group.xml",
        "tests/fixtures/negative/xml_no_attrs.xml",
    ),
)


def _eval_xml_kanban_box(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match KANBAN_TEMPLATE observations with t-name='kanban-box'."""
    if observation.kind != "KANBAN_TEMPLATE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a KANBAN_TEMPLATE observation.")

    t_name = (observation.data or {}).get("t-name") or (observation.data or {}).get("t_name")
    if t_name == "kanban-box":
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="Legacy Kanban template t-name='kanban-box' (replaced by t-name='card' in Odoo 18+).",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="KANBAN_TEMPLATE with t-name='kanban-box'.",
                    details=observation.data or {},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a kanban-box template.")


XML19_KANBAN_BOX = RuleDefinition(
    rule_id="XML19-KANBAN-BOX-001",
    title="Legacy Kanban t-name='kanban-box' QWeb template",
    explanation=(
        "Since Odoo 18, Kanban views use t-name='card' instead of the legacy t-name='kanban-box' template."
    ),
    suggestion="Migrate Kanban template from t-name='kanban-box' to the Odoo 18/19 t-name='card' structure.",
    observation_kinds=("KANBAN_TEMPLATE",),
    packs=("17_to_18", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_kanban_box",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_kanban_box.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_kanban_card.xml",
        "tests/fixtures/negative/xml_no_attrs.xml",
    ),
)


def _eval_xml_view_model_renamed(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match VIEW_MODEL observations referencing a model renamed in the target Odoo version."""
    if observation.kind != "VIEW_MODEL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a VIEW_MODEL observation.")
    target_version = int(context.get("target_version") or 19)
    old_model = str((observation.data or {}).get("model") or "").strip()
    model_renames = get_model_renames(target_version)
    if old_model in model_renames:
        new_model = model_renames[old_model]
        can_auto_remap = target_index is None or target_index.has_model(new_model)
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"View model '{old_model}' was renamed to '{new_model}' in Odoo {target_version}.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"View references renamed model '{old_model}'.",
                    details={"old_model": old_model, "new_model": new_model},
                ),
            ),
            target_context={
                "fix_policy": FixPolicy.SAFE_AUTO if can_auto_remap else FixPolicy.MANUAL,
                "fix_risk": FixRisk.MECHANICAL if can_auto_remap else FixRisk.SEMANTIC,
            },
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Model not in rename list.")


XML19_VIEW_MODEL_RENAMED = RuleDefinition(
    rule_id="XML19-VIEW-MODEL-RENAMED-001",
    title="View model references renamed target Odoo model",
    explanation=(
        "An ir.ui.view record specifies a model that was renamed in the target Odoo version "
        "(e.g. 'hr.contract' -> 'hr.version' in Odoo 19)."
    ),
    suggestion="Update the view model to its target Odoo replacement.",
    observation_kinds=("VIEW_MODEL",),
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
    evaluator_id="xml_view_model_renamed",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_inherit_missing.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_inherit_valid.xml",),
)


def _eval_xml_view_field_rename(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_FIELD or VIEW_NODE in views/subviews using renamed or removed target Odoo core fields."""
    obs_ctx = observation.context or {}
    is_view_arch = bool(obs_ctx.get("view_arch")) and obs_ctx.get("record_model") == "ir.ui.view"
    is_data_field = (
        observation.kind == "XML_FIELD"
        and not obs_ctx.get("view_arch")
        and bool(obs_ctx.get("record_model"))
        and obs_ctx.get("record_model") != "ir.ui.view"
    )
    if not is_view_arch and not is_data_field:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside an ir.ui.view arch or data record.")

    view_model = (
        (_resolve_effective_xml_view_model(obs_ctx, context, target_index) or "")
        if is_view_arch
        else str(obs_ctx.get("record_model") or "")
    )
    if not view_model:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="View model is unknown.")

    target_version = int(context.get("target_version") or 19)
    direct_renames = get_direct_renamed_fields(target_version)

    data = observation.data or {}
    if observation.kind == "VIEW_NODE":
        decorations = data.get("decorations") or {}
        if target_version >= 19 and view_model == "stock.move" and any("scrapped" in str(v) for v in decorations.values()):
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason="stock.move.scrapped was removed in Odoo 19; remove 'scrapped' from list/tree decoration attributes.",
                target_context={
                    "model": view_model,
                    "action": "remove_decoration",
                    "old_field": "scrapped",
                    "tag": data.get("tag") or "list",
                },
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason="View decoration references removed field 'scrapped' on stock.move.",
                        details={"model": view_model, "decorations": decorations},
                    ),
                ),
            )
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No obsolete decoration on view node.")

    if observation.kind == "XML_FIELD":
        field_name = data.get("name") or ""
        if target_version >= 19 and view_model == "stock.move" and field_name == "scrapped":
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason="stock.move.scrapped was removed in Odoo 19; remove <field name='scrapped'/> from view.",
                target_context={
                    "model": view_model,
                    "action": "remove_field",
                    "old_field": "scrapped",
                },
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason="View references removed field 'scrapped' on stock.move.",
                        details={"model": view_model, "field": field_name},
                    ),
                ),
            )
        replacement = direct_renames.get((view_model, field_name))
        if replacement:
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason=f"View field '{field_name}' on '{view_model}' was renamed to '{replacement}' in Odoo {target_version}.",
                target_context={
                    "model": view_model,
                    "action": "rename",
                    "old_field": field_name,
                    "target_field": replacement,
                },
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason=f"View <field name='{field_name}'> belongs to '{view_model}' (renamed to '{replacement}').",
                        details={"model": view_model, "old_field": field_name, "target_field": replacement},
                    ),
                ),
            )
        filter_domain = data.get("filter_domain") or ""
        if filter_domain:
            proj_fields = (context.get("project_fields") or {}).get(view_model, ())
            for (m_name, old_f), new_f in direct_renames.items():
                if m_name != view_model or old_f in proj_fields:
                    continue
                if re.search(rf"\(\s*(['\"]){re.escape(old_f)}\1\s*,", filter_domain):
                    return RuleEvaluationResult(
                        state=EvaluationState.MATCH,
                        reason=(
                            f"filter_domain on '{view_model}' references renamed Odoo {target_version} "
                            f"field '{old_f}' (renamed to '{new_f}')."
                        ),
                        target_context={
                            "model": view_model,
                            "action": "rename_filter_domain",
                            "old_field": old_f,
                            "target_field": new_f,
                        },
                        evidence=(
                            EvidenceResolution(
                                state=EvidenceState.SATISFIED,
                                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                                reason=f"filter_domain uses '{old_f}' on '{view_model}' (renamed to '{new_f}').",
                                details={"model": view_model, "old_field": old_f, "target_field": new_f},
                            ),
                        ),
                    )

    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a renamed or removed view field.")


XML19_VIEW_FIELD_RENAME = RuleDefinition(
    rule_id="XML19-VIEW-FIELD-RENAME-001",
    title="XML view or subview uses renamed or removed core field",
    explanation=(
        "An ir.ui.view or embedded relational subview references a core field that was renamed "
        "(e.g. quantity_done -> quantity on stock.move in Odoo 17+, payment.ref -> memo in Odoo 18+, "
        "product_uom -> product_uom_id or taxes_id -> tax_ids in Odoo 19) "
        "or removed (stock.move.scrapped in Odoo 19)."
    ),
    suggestion="Rename the view field to its target Odoo name or remove obsolete field references.",
    observation_kinds=("XML_FIELD", "VIEW_NODE"),
    packs=("common", "16_to_17", "17_to_18", "18_to_19", "target_17", "target_18", "target_19"),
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
    evaluator_id="xml_view_field_rename",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_direct_renamed_fields.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_xml_res_config_settings(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match RES_CONFIG_SETTINGS_LEGACY observations on res.config.settings views."""
    if observation.kind != "RES_CONFIG_SETTINGS_LEGACY":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a RES_CONFIG_SETTINGS_LEGACY observation.")
    target_version = int(context.get("target_version") or 19)
    data = observation.data or {}
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            "res.config.settings view uses legacy Bootstrap settings layout "
            "(app_settings_block / o_settings_container / o_setting_box / <div position='...'>) "
            f"instead of Odoo {target_version} <app>, <block>, and <setting> tags."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Detected legacy res.config.settings structure.",
                details=data,
            ),
        ),
    )


XML19_RES_CONFIG_SETTINGS = RuleDefinition(
    rule_id="XML19-RES-CONFIG-SETTINGS-001",
    title="Legacy res.config.settings Bootstrap layout in Odoo 17+",
    explanation=(
        "In Odoo 17–19, res.config.settings views replaced legacy Bootstrap containers "
        "(div.app_settings_block, div.o_settings_container, div.o_setting_box, div.o_setting_left_pane, div.o_setting_right_pane) "
        "with semantic <app>, <block>, and <setting> components."
    ),
    suggestion="Convert legacy res.config.settings HTML containers and XPath locators to <app>, <block>, and <setting> tags.",
    observation_kinds=("RES_CONFIG_SETTINGS_LEGACY",),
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
    evaluator_id="xml_res_config_settings",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_xpath_broken.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_xpath_valid.xml",),
)


def _eval_xml_qweb_destructive_page_replace(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XPATH position='replace' on //div[@class='page'] or //div[hasclass('page')] in a non-primary extension QWeb template."""
    if observation.kind != "XPATH":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XPATH observation.")
    obs_ctx = observation.context or {}
    if not obs_ctx.get("qweb_template"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside a QWeb <template>.")
    data = observation.data or {}
    pos = (data.get("position") or "").strip()
    selector = (data.get("selector") or "").strip()
    tmpl_id = (obs_ctx.get("view_xmlid") or "").strip()
    parent_xmlid = (obs_ctx.get("parent_xmlid") or "").strip()
    tmpl_full_xmlid = f"{observation.module}.{tmpl_id}" if (tmpl_id and "." not in tmpl_id) else tmpl_id
    primary = str(obs_ctx.get("template_primary") or "").strip().lower() in ("true", "1")

    if (
        pos == "replace"
        and tmpl_id
        and parent_xmlid
        and tmpl_full_xmlid != parent_xmlid
        and not primary
        and re.search(r"//div\[(?:@class=['\"]page['\"]|hasclass\(['\"]page['\"]\))\]$", selector)
    ):
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=(
                f"Template '{tmpl_id}' inherits '{parent_xmlid}' without primary='True' and replaces the entire '.page' container "
                f"({selector}), which destructively overwrites the parent report layout and breaks downstream XPath hooks "
                "(such as div[@name='address_same_block']). Add primary='True' if this is a standalone report template, "
                "and use hasclass('page') instead of @class='page'."
            ),
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Non-primary extension template '{tmpl_id}' replaces '{selector}' on '{parent_xmlid}'.",
                    details={"template_id": tmpl_id, "parent_xmlid": parent_xmlid, "selector": selector},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a destructive non-primary .page replacement.")


XML19_QWEB_DESTRUCTIVE_PAGE_REPLACE = RuleDefinition(
    rule_id="XML19-QWEB-DESTRUCTIVE-PAGE-REPLACE-001",
    title="Extension QWeb report template replaces entire .page container without primary='True'",
    explanation=(
        "A QWeb <template> with a distinct ID inherits a base report template without primary='True' and replaces "
        "//div[@class='page'] or //div[hasclass('page')]. In Odoo 17+, this overwrites the parent report layout globally "
        "and breaks downstream XPath hooks (such as div[@name='address_same_block'])."
    ),
    suggestion="Add primary='True' to the <template> if it is a standalone report template, and use hasclass('page') in the XPath.",
    observation_kinds=("XPATH",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_qweb_destructive_page_replace",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_xpath_broken.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_xpath_valid.xml",),
)


def _eval_xml_view_expr_field_missing(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Report identifiers in view invisible/readonly/required/column_invisible expressions absent from target model."""
    if observation.kind != "XML_VIEW_EXPR_IDENTIFIERS" or target_index is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_VIEW_EXPR_IDENTIFIERS observation or target index unavailable.")
    obs_context = observation.context or {}
    if obs_context.get("record_model") != "ir.ui.view" or not obs_context.get("view_arch"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside an ir.ui.view arch.")
    resolved_model = _resolve_effective_xml_view_model(obs_context, context, target_index)
    if not resolved_model:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="View model is not resolved.")
    if target_index.check_model_coverage().value != "complete_for_query" or not target_index.metadata.community_root:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target model coverage is incomplete.")
    if resolved_model not in target_index.data.fields:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target field inventory for this model is unavailable.")

    project_fields = context.get("project_fields") or {}
    model_proj_fields = project_fields.get(resolved_model, ())
    identifiers = (observation.data or {}).get("identifiers") or []
    missing: list[str] = []
    for ident in identifiers:
        if ident in _MAGIC_ORM_FIELDS or ident in model_proj_fields:
            continue
        exists, certainty, _ = target_index.model_has_field(resolved_model, ident)
        if not exists and certainty is not InheritanceCertainty.UNKNOWN:
            missing.append(ident)
    if not missing:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="All expression fields exist on target model.")

    attr_name = (observation.data or {}).get("attr") or "invisible"
    providers = sorted({item.location.module for item in target_index.model_providers(resolved_model)})
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"View {attr_name} expression references field(s) {missing} absent from target model '{resolved_model}'.",
        target_context={
            "model": resolved_model,
            "fields": missing,
            "attr": attr_name,
            "target_providers": providers,
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"View {attr_name} expression uses {missing}.",
                details={"model": resolved_model, "attr": attr_name, "missing_fields": missing},
            ),
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.TARGET_FIELD_ABSENT_CERTAIN,
                reason="Complete target index confirms the referenced expression field(s) are absent.",
                details={"model": resolved_model, "missing_fields": missing, "providers": providers},
            ),
        ),
    )


XML19_VIEW_EXPR_FIELD_MISSING = RuleDefinition(
    rule_id="XML19-VIEW-EXPR-FIELD-MISSING-001",
    title="View modifier expression references a field absent from the target Odoo model",
    explanation=(
        "An Odoo 17+ inline modifier expression (invisible, readonly, required, column_invisible) "
        "references a field name not present on the resolved target Odoo model."
    ),
    suggestion="Update or remove the missing field reference in the view modifier expression.",
    observation_kinds=("XML_VIEW_EXPR_IDENTIFIERS",),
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
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_FIELD_ABSENT_CERTAIN),
    evaluator_id="xml_view_expr_field_missing",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_013_xml_view_expr_field_missing/before/views/view.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_013_xml_view_expr_field_missing/after/views/view.xml",),
)


def _eval_qweb_partner_mobile(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match QWeb expressions referencing '.partner_id.mobile' for SAFE_AUTO rename to '.phone'."""
    if observation.kind not in {"QWEB_IF", "QWEB_ELIF", "QWEB_FOREACH", "QWEB_FIELD", "QWEB_ESC", "QWEB_OUT"}:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a QWeb expression observation.")
    project_fields = context.get("project_fields") or {}
    if "mobile" in project_fields.get("res.partner", ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field 'mobile' is declared on res.partner in custom project.")
    data = observation.data or {}
    for attr_name, expr in data.items():
        if isinstance(expr, str) and _QWEB_PARTNER_MOBILE_RE.search(expr):
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason="res.partner.mobile was removed and merged into phone in Odoo 19; QWeb expression will raise AttributeError.",
                target_context={
                    "model": "res.partner",
                    "attr": attr_name,
                    "expr": expr,
                    "old_field": "mobile",
                    "target_field": "phone",
                },
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason=f"QWeb attribute {attr_name!r} references removed res.partner.mobile.",
                        details={"attr": attr_name, "expr": expr},
                    ),
                ),
            )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No proven res.partner '.mobile' reference in QWeb expression.")


XML19_QWEB_PARTNER_MOBILE = RuleDefinition(
    rule_id="XML19-QWEB-PARTNER-MOBILE-001",
    title="QWeb template references removed res.partner.mobile in Odoo 19",
    explanation=(
        "In Odoo 19, 'res.partner.mobile' was removed and merged into 'phone'. QWeb expressions such as "
        "'o.partner_id.mobile' raise QWebError/AttributeError when rendering reports or templates."
    ),
    suggestion="Replace 'partner_id.mobile' with 'partner_id.phone' in QWeb template expressions.",
    observation_kinds=("QWEB_IF", "QWEB_ELIF", "QWEB_FOREACH", "QWEB_FIELD", "QWEB_ESC", "QWEB_OUT"),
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
    evaluator_id="qweb_partner_mobile",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_direct_renamed_fields.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_xml_list_column_invisible(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match <field invisible='1'|'True'/> columns inside <tree>/<list> views that should use column_invisible='True' in Odoo 17+."""
    if observation.kind != "XML_FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD observation.")
    obs_ctx = observation.context or {}
    if not obs_ctx.get("view_arch") or obs_ctx.get("record_model") != "ir.ui.view":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside an ir.ui.view arch.")
    if obs_ctx.get("view_container_tag") not in {"tree", "list"}:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field is not a direct column of <tree>/<list>.")

    data = observation.data or {}
    inv = (data.get("invisible") or "").strip()
    if inv not in {"1", "True", "true"}:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Does not have unconditional invisible='1'/'True'.")
    if data.get("column_invisible") is not None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Already defines column_invisible.")
    attrs_raw = data.get("attrs")
    if attrs_raw is not None:
        try:
            attrs_val = ast.literal_eval(str(attrs_raw).strip())
        except Exception:
            attrs_val = None
        if not isinstance(attrs_val, dict) or "invisible" in attrs_val or "column_invisible" in attrs_val:
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Already defines attrs with invisible/column_invisible or unparseable attrs.")

    target_version = int(context.get("target_version") or 19)
    field_name = data.get("name") or ""
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"Field '{field_name}' inside <{obs_ctx.get('view_container_tag')}> uses invisible={inv!r}; "
            f"in Odoo {target_version}, hiding a list column requires column_invisible='True'."
        ),
        target_context={"field_name": field_name, "invisible": inv},
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"List/tree column <field name='{field_name}'> uses invisible={inv!r} instead of column_invisible='True'.",
                details={"field_name": field_name, "invisible": inv, "container": obs_ctx.get("view_container_tag")},
            ),
        ),
    )


XML17_LIST_COLUMN_INVISIBLE = RuleDefinition(
    rule_id="XML17-LIST-COLUMN-INVISIBLE-001",
    title="Unconditional invisible='1'/'True' on <tree>/<list> field should use column_invisible='True'",
    explanation=(
        "In Odoo 17+, 'invisible' on a <field> inside a <tree>/<list> view hides cell values per row while "
        "keeping an empty column header visible; hiding the entire column requires column_invisible='True'."
    ),
    suggestion="Replace invisible='1' (or invisible='True') with column_invisible='True' on <tree>/<list> fields.",
    observation_kinds=("XML_FIELD",),
    packs=("common", "16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BEHAVIOR,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_list_column_invisible",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_list_column_invisible.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_xml_qweb_t_esc(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match deprecated t-esc directive in server-side QWeb templates (replaced by t-out in Odoo 15+)."""
    if observation.kind != "QWEB_ESC":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a QWEB_ESC observation.")
    obs_ctx = observation.context or {}
    if not (obs_ctx.get("qweb_template") or obs_ctx.get("record_model") == "ir.ui.view"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside a server-side QWeb template.")
    data = observation.data or {}
    if data.get("has_t_out"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Element already defines t-out.")
    expr = data.get("t-esc") or ""
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Server-side QWeb directive t-esc={expr!r} is deprecated in Odoo {target_version}; replace with t-out.",
        target_context={"expr": expr},
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Deprecated QWeb attribute t-esc={expr!r} detected.",
                details={"t-esc": expr},
            ),
        ),
    )


XML17_QWEB_T_ESC = RuleDefinition(
    rule_id="XML17-QWEB-T-ESC-001",
    title="Deprecated QWeb directive 't-esc' in server-side template (replace with 't-out')",
    explanation=(
        "Since Odoo 15+, server-side QWeb deprecated 't-esc' in favor of 't-out' (which automatically escapes "
        "plain strings unless wrapped in markupsafe.Markup) and logs deprecation warnings in dev mode."
    ),
    suggestion="Replace 't-esc' with 't-out' in server-side QWeb templates.",
    observation_kinds=("QWEB_ESC",),
    packs=("common", "14_to_15", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.DEPRECATION,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_qweb_t_esc",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_qweb_t_esc.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_xpath_valid.xml",),
)


def _eval_xml_view_context_active_id(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect bare 'active_id' inside ir.ui.view context='...' expressions (rejected in Odoo 19)."""
    if observation.kind != "XML_VIEW_CONTEXT_ACTIVE_ID":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_VIEW_CONTEXT_ACTIVE_ID observation.")
    obs_ctx = observation.context or {}
    if obs_ctx.get("record_model") != "ir.ui.view" or not obs_ctx.get("view_arch"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside ir.ui.view arch.")
    view_model = _resolve_effective_xml_view_model(obs_ctx, context, target_index) or ""
    project_fields = context.get("project_fields") or {}
    if view_model and "active_id" in project_fields.get(view_model, ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Model explicitly defines field 'active_id'.")
    data = observation.data or {}
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"View context expression references 'active_id' on model '{view_model or 'unknown'}', "
            "which fails Odoo 19 view field validation; use 'id' instead."
        ),
        target_context={"model": view_model, "tag": data.get("tag") or "button"},
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="ir.ui.view context attribute references bare 'active_id'.",
                details={"model": view_model, "expr": data.get("expr") or ""},
            ),
        ),
    )


XML19_VIEW_CONTEXT_ACTIVE_ID = RuleDefinition(
    rule_id="XML19-VIEW-CONTEXT-ACTIVE-ID-001",
    title="View context expression uses bare 'active_id' instead of 'id' in Odoo 19",
    explanation=(
        "In Odoo 19, ir.ui.view validation checks identifiers inside context='...' attributes against the view model's "
        "fields. Using bare 'active_id' (e.g. context=\"{'active_id': active_id}\") raises ParseError: field 'active_id' "
        "does not exist in model."
    ),
    suggestion="Replace bare 'active_id' with 'id' in view context expressions (e.g. context=\"{'active_id': id}\").",
    observation_kinds=("XML_VIEW_CONTEXT_ACTIVE_ID",),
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
    evaluator_id="xml_view_context_active_id",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_027_xml_view_context_active_id/before/views/demo.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_027_xml_view_context_active_id/after/views/demo.xml",),
)


def _eval_xml_list_editable_invalid(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match list/tree VIEW_NODEs whose 'editable' attribute is not 'top' or 'bottom'."""
    if observation.kind != "VIEW_NODE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a VIEW_NODE observation.")
    data = observation.data or {}
    tag = str(data.get("tag") or "")
    if tag not in {"tree", "list"}:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a tree/list view node.")
    if "editable" not in data:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No editable attribute present.")
    editable = (data.get("editable") or "").strip()
    if editable in {"top", "bottom"}:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Valid editable='{editable}'.")
    obs_ctx = observation.context or {}
    if obs_ctx.get("record_model") != "ir.ui.view" or not obs_ctx.get("view_arch"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside ir.ui.view arch.")
    view_model = _resolve_effective_xml_view_model(obs_ctx, context, target_index) or ""
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"<{tag} editable=\"{editable}\"> is invalid in Odoo 19; list editable must be 'top' or 'bottom'.",
        target_context={"model": view_model, "tag": tag, "editable": editable},
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"List/tree view has invalid editable='{editable}'.",
                details={"tag": tag, "editable": editable, "model": view_model},
            ),
        ),
    )


XML19_LIST_EDITABLE_INVALID = RuleDefinition(
    rule_id="XML19-LIST-EDITABLE-INVALID-001",
    title="List/tree view uses invalid 'editable' attribute value in Odoo 19",
    explanation=(
        "Odoo 19 strictly validates the 'editable' attribute on <list> views and raises ParseError unless it is "
        "'top' or 'bottom'."
    ),
    suggestion="Set editable='top' or editable='bottom', or remove the editable attribute if inline editing is not intended.",
    observation_kinds=("VIEW_NODE",),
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
    evaluator_id="xml_list_editable_invalid",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_028_xml_list_editable_invalid/before/views/demo.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_028_xml_list_editable_invalid/after/views/demo.xml",),
)
