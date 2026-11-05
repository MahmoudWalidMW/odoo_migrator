"""Phase 4 verified starter migration rules for Odoo 16→19.

Every rule here is independently derived from the Phase 4 plan's Step 4 categories
and verified against the local Odoo 19 target source. No rules are copied from
any legacy migration script.

Rule ID convention: {LANG}{VERSION}-{CATEGORY}-{SUBCATEGORY}-{SEQ}
"""

from typing import Any

from odoo_migrator.domain.enums import Confidence, EvidenceType, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.domain.evidence import Evidence
from odoo_migrator.rules.evaluation import (
    EvaluationState,
    EvidenceResolution,
    EvidenceState,
    RuleEvaluationResult,
    get_default_evaluator_registry,
)
from odoo_migrator.rules.registry import EvidenceRequirement, RuleDefinition, RuleLifecycle, RuleRegistry
from odoo_migrator.target_index.builder import TargetSourceIndex


# ═══════════════════════════════════════════════════════════════════════════
# Custom evaluators — each applies data-level filtering, not just kind match
# ═══════════════════════════════════════════════════════════════════════════


def _eval_api_decorator(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match FUNCTION or CALL observations using removed decorators @api.one or @api.multi."""
    target = "api.one" if "API-ONE" in rule.rule_id else "api.multi"

    if observation.kind == "FUNCTION":
        decorators = (observation.data or {}).get("decorators", [])
        if any(d and target in str(d) for d in decorators):
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason=f"Detected function using removed decorator @{target}.",
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason=f"FUNCTION observation has decorator '{target}'.",
                        details={"decorator": target, "function": (observation.data or {}).get("name")},
                    ),
                ),
            )

    if observation.kind == "CALL":
        callee = (observation.data or {}).get("callee") or ""
        if callee and (callee == target or callee.endswith(f".{target.split('.')[-1]}")):
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason=f"Detected call to removed decorator @{target}.",
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason=f"CALL to '{callee}' matches removed decorator '{target}'.",
                        details={"callee": callee},
                    ),
                ),
            )

    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Does not use decorator @{target}.")


def _eval_route_type_json(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match @route(type='json') calls."""
    if observation.kind != "CALL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CALL observation.")

    callee = (observation.data or {}).get("callee") or ""
    keywords = (observation.data or {}).get("keywords") or {}
    is_route = callee in ("route", "http.route") or (callee and callee.endswith(".route"))

    if is_route and keywords.get("type") == "json":
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="@route(type='json') is deprecated in Odoo 19 (replaced by type='jsonrpc').",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Route with type='json' detected.",
                    details={"callee": callee, "type": "json"},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a route(type='json') call.")


def _eval_osv_import(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match imports from odoo.osv."""
    data = observation.data or {}
    module = data.get("module") or ""

    if observation.kind == "FROM_IMPORT" and (module == "odoo.osv" or module.startswith("odoo.osv.")):
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="'from odoo.osv import ...' is deprecated in Odoo 19.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Import from deprecated odoo.osv module.",
                    details={"module": module},
                ),
            ),
        )
    if observation.kind == "IMPORT" and (module == "odoo.osv" or module.startswith("odoo.osv.")):
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="'import odoo.osv' is deprecated in Odoo 19.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Import of deprecated odoo.osv module.",
                    details={"module": module},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an odoo.osv import.")


def _eval_field_param_select(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match FIELD observations using the deprecated select= parameter."""
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD observation.")

    keywords = (observation.data or {}).get("keywords", {})
    if "select" in keywords:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="Field declaration uses deprecated parameter 'select' (renamed to 'index').",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"FIELD uses deprecated parameter 'select={keywords.get('select')}'.",
                    details={"select": keywords.get("select"), "field": (observation.data or {}).get("name")},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No 'select' parameter.")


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
    if attrs:
        tag = (observation.data or {}).get("tag", "element")
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Legacy 'attrs' attribute on view {tag} element.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"{observation.kind} with attrs='{attrs}'.",
                    details={"attrs": attrs, "tag": tag},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No 'attrs' attribute.")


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
    if states:
        tag = (observation.data or {}).get("tag", "element")
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Legacy 'states' attribute on view {tag} element.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"{observation.kind} with states='{states}'.",
                    details={"states": states, "tag": tag},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No 'states' attribute.")


def _eval_manifest_missing_dep(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match MANIFEST_DEPENDS observations where a dependency is absent from a complete target index."""
    if observation.kind != "MANIFEST_DEPENDS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MANIFEST_DEPENDS observation.")

    deps = (observation.data or {}).get("value", [])
    if not isinstance(deps, list) or not deps:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No dependencies listed in manifest.")

    if target_index is None:
        return RuleEvaluationResult(
            state=EvaluationState.INSUFFICIENT_EVIDENCE,
            reason="Target source index is unavailable; cannot confirm dependency absence.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.UNKNOWN,
                    requirement=EvidenceRequirement.TARGET_MODULE_ABSENT_CERTAIN,
                    reason="Target index unavailable.",
                ),
            ),
        )

    # In accordance with DEC-007, global absence claims require proven completeness
    if not target_index.metadata.is_complete_target:
        for dep in deps:
            if not target_index.has_module(dep):
                return RuleEvaluationResult(
                    state=EvaluationState.INSUFFICIENT_EVIDENCE,
                    reason=f"Dependency '{dep}' not found, but target index is incomplete; absence cannot be confirmed.",
                    evidence=(
                        EvidenceResolution(
                            state=EvidenceState.UNKNOWN,
                            requirement=EvidenceRequirement.TARGET_MODULE_ABSENT_CERTAIN,
                            reason=f"Partial index cannot assert absence of '{dep}'.",
                            details={"dependency": dep, "is_complete_target": False},
                        ),
                    ),
                )
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="All dependencies present in target index.")

    # Target index is complete: check for missing dependencies
    missing_deps = [dep for dep in deps if not target_index.has_module(dep)]
    if not missing_deps:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="All dependencies exist in target index.")

    items = []
    for dep in missing_deps:
        items.append({
            "key": dep,
            "dependency": dep,
            "reason": f"Manifest depends on absent module '{dep}'.",
            "message": f"Module dependency '{dep}' in __manifest__.py does not exist in target Odoo 19 source index.",
            "evidence": [
                Evidence(
                    evidence_type=EvidenceType.TARGET_SOURCE,
                    detail=f"Module '{dep}' is confirmed absent from complete target index.",
                    metadata={"dependency": dep, "is_complete_target": True},
                )
            ],
        })

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Found {len(missing_deps)} missing module dependencies in target Odoo 19 source index: {missing_deps}",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Manifest depends on missing module(s): {missing_deps}.",
                details={"missing_dependencies": missing_deps},
            ),
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.TARGET_MODULE_ABSENT_CERTAIN,
                reason="Missing module(s) confirmed absent from complete target index.",
                details={"missing_dependencies": missing_deps, "is_complete_target": True},
            ),
        ),
        items=tuple(items),
    )


def _eval_manifest_version_prefix(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match MANIFEST_VERSION observations where the version does not start with expected target prefix."""
    if observation.kind != "MANIFEST_VERSION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MANIFEST_VERSION observation.")

    version_str = str((observation.data or {}).get("value", ""))
    target_version = context.get("target_version", 19)
    expected_prefix = f"{target_version}.0."
    if not version_str.startswith(expected_prefix):
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Manifest version '{version_str}' does not start with target prefix '{expected_prefix}'.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Manifest version is '{version_str}' (expected prefix '{expected_prefix}').",
                    details={"version": version_str, "expected_prefix": expected_prefix},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Version has valid prefix '{expected_prefix}'.")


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


# ═══════════════════════════════════════════════════════════════════════════
# Rule definitions
# ═══════════════════════════════════════════════════════════════════════════

PY16_DECORATOR_API_ONE = RuleDefinition(
    rule_id="PY16-DECO-API-ONE-001",
    title="Removed @api.one decorator",
    explanation=(
        "@api.one was removed in Odoo 13 and is absent from the Odoo 19 API module. "
        "Code using this decorator will raise an AttributeError at runtime."
    ),
    suggestion="Remove the @api.one decorator. Methods now operate on recordsets directly.",
    observation_kinds=("FUNCTION", "CALL"),
    packs=("common",),
    from_min=16,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.CONTEXTUAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="api_decorator",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_api_one.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_api_model.py",
        "tests/fixtures/negative/py_api_one_comment.py",
    ),
)

PY16_DECORATOR_API_MULTI = RuleDefinition(
    rule_id="PY16-DECO-API-MULTI-001",
    title="Removed @api.multi decorator",
    explanation=(
        "@api.multi was removed in Odoo 13 and is absent from the Odoo 19 API module. "
        "Code using this decorator will raise an AttributeError at runtime."
    ),
    suggestion="Remove the @api.multi decorator. Multi-record behavior is the default.",
    observation_kinds=("FUNCTION", "CALL"),
    packs=("common",),
    from_min=16,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.CONTEXTUAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="api_decorator",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_api_multi.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_api_model.py",
        "tests/fixtures/negative/py_api_multi_comment.py",
    ),
)

PY19_ROUTE_TYPE_JSON = RuleDefinition(
    rule_id="PY19-HTTP-ROUTE-JSON-001",
    title="Deprecated @route(type='json') in Odoo 19",
    explanation=(
        "Since Odoo 19, @route(type='json') is a deprecated alias for @route(type='jsonrpc'). "
        "While it still works with a deprecation warning, it should be updated."
    ),
    suggestion="Replace type='json' with type='jsonrpc' in @route() decorators.",
    observation_kinds=("CALL",),
    packs=("18_to_19",),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.DEPRECATION,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.CONTEXTUAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="route_type_json",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_route_json.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_route_http.py",
        "tests/fixtures/negative/py_route_jsonrpc.py",
    ),
)

PY19_OSV_IMPORT = RuleDefinition(
    rule_id="PY19-IMPORT-OSV-001",
    title="Deprecated odoo.osv import in Odoo 19",
    explanation=(
        "Since Odoo 19, odoo.osv is deprecated (emits DeprecationWarning). "
        "Use odoo.fields.Domain instead."
    ),
    suggestion="Replace 'from odoo.osv import ...' with appropriate odoo.fields imports.",
    observation_kinds=("FROM_IMPORT", "IMPORT"),
    packs=("18_to_19",),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.DEPRECATION,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.CONTEXTUAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="osv_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_osv_import.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_normal_import.py",
        "tests/fixtures/negative/py_osv_in_string.py",
    ),
)

PY16_FIELD_PARAM_SELECT = RuleDefinition(
    rule_id="PY16-FIELD-PARAM-SELECT-001",
    title="Deprecated 'select' parameter in fields.* declaration",
    explanation=(
        "The 'select' parameter in fields.* was renamed to 'index'. "
        "In Odoo 19, 'select' is invalid and ignored or raises an error."
    ),
    suggestion="Replace 'select=True' with 'index=True' (or 'index=False').",
    observation_kinds=("FIELD",),
    packs=("common",),
    from_min=16,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="field_param_select",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_field_select.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_field_index.py",
        "tests/fixtures/negative/py_normal_import.py",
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
    packs=("17_to_18",),
    from_min=16,
    from_max=17,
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

XML17_LEGACY_ATTRS = RuleDefinition(
    rule_id="XML17-VIEW-ATTRS-001",
    title="Legacy 'attrs' attribute in view definition",
    explanation=(
        "The 'attrs' attribute on view elements is a legacy pattern removed in Odoo 17. "
        "In Odoo 17+, use inline attributes (invisible, readonly, required) with domain expressions."
    ),
    suggestion="Migrate 'attrs' usage to inline domain attributes. Manual review required.",
    observation_kinds=("XML_FIELD", "XML_ELEMENT"),
    packs=("16_to_17",),
    from_min=16,
    from_max=16,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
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

XML17_LEGACY_STATES = RuleDefinition(
    rule_id="XML17-VIEW-STATES-001",
    title="Legacy 'states' attribute in view definition",
    explanation=(
        "The 'states' attribute on view elements is a legacy visibility pattern removed in Odoo 17. "
        "In Odoo 17+, use inline 'invisible' with a domain expression instead."
    ),
    suggestion="Migrate 'states' to invisible domain expressions. Manual review required.",
    observation_kinds=("XML_FIELD", "XML_ELEMENT"),
    packs=("16_to_17",),
    from_min=16,
    from_max=16,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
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

MAN19_MISSING_DEPEND = RuleDefinition(
    rule_id="MAN19-DEP-MISSING-001",
    title="Manifest dependency references target-missing module",
    explanation=(
        "A module dependency in __manifest__.py 'depends' does not exist "
        "in the target Odoo 19 source index. This will cause an installation error."
    ),
    suggestion="Remove or replace the missing dependency. Verify the module was not renamed or merged.",
    observation_kinds=("MANIFEST_DEPENDS",),
    packs=("target_19",),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME, Scope.FRESH_INSTALL),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(
        EvidenceRequirement.SOURCE_OBSERVATION,
        EvidenceRequirement.TARGET_MODULE_ABSENT_CERTAIN,
    ),
    evaluator_id="manifest_missing_dep",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/manifest_missing_dep.py",
        "tests/fixtures/positive/manifest_multi_missing_dep.py",
    ),
    negative_fixtures=(
        "tests/fixtures/negative/manifest_valid_dep.py",
        "tests/fixtures/negative/manifest_base_dep.py",
    ),
)

MAN19_VERSION_PREFIX = RuleDefinition(
    rule_id="MAN19-VERSION-PREFIX-001",
    title="Manifest version prefix mismatch for Odoo 19",
    explanation=(
        "The manifest 'version' does not start with the target version prefix '19.0.'. "
        "In Odoo 19, addon versions should be prefixed with '19.0.'."
    ),
    suggestion="Update the version string in __manifest__.py to start with '19.0.' (e.g. '19.0.1.0.0').",
    observation_kinds=("MANIFEST_VERSION",),
    packs=("target_19",),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME, Scope.DESCRIPTION),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="manifest_version_prefix",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/manifest_old_version.py",),
    negative_fixtures=(
        "tests/fixtures/negative/manifest_valid_version.py",
        "tests/fixtures/negative/manifest_valid_dep.py",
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
    packs=("16_to_17",),
    from_min=16,
    from_max=16,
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

JS17_REQUIRE = RuleDefinition(
    rule_id="JS17-LEGACY-REQUIRE-001",
    title="Legacy require() in runtime custom JavaScript",
    explanation=(
        "require() is the legacy Odoo module import pattern used with odoo.define(). "
        "In Odoo 17+, runtime custom code should use ES module imports."
    ),
    suggestion="Review and migrate require() calls to ES module imports.",
    observation_kinds=("REQUIRE",),
    packs=("16_to_17",),
    from_min=16,
    from_max=16,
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


# ═══════════════════════════════════════════════════════════════════════════
# Collections and Registries
# ═══════════════════════════════════════════════════════════════════════════

STARTER_RULES: tuple[RuleDefinition, ...] = (
    PY16_DECORATOR_API_ONE,
    PY16_DECORATOR_API_MULTI,
    PY19_ROUTE_TYPE_JSON,
    PY19_OSV_IMPORT,
    PY16_FIELD_PARAM_SELECT,
    XML18_TREE_TO_LIST,
    XML17_LEGACY_ATTRS,
    XML17_LEGACY_STATES,
    MAN19_MISSING_DEPEND,
    MAN19_VERSION_PREFIX,
    JS17_ODOO_DEFINE,
    JS17_REQUIRE,
)

CUSTOM_EVALUATOR_BINDINGS: dict[str, Any] = {
    "api_decorator": _eval_api_decorator,
    "route_type_json": _eval_route_type_json,
    "osv_import": _eval_osv_import,
    "field_param_select": _eval_field_param_select,
    "tree_view_node": _eval_tree_view_node,
    "legacy_attrs": _eval_legacy_attrs,
    "legacy_states": _eval_legacy_states,
    "manifest_missing_dep": _eval_manifest_missing_dep,
    "manifest_version_prefix": _eval_manifest_version_prefix,
    "js_legacy_define": _eval_js_legacy_define,
    "js_legacy_require": _eval_js_legacy_require,
}


def build_starter_evaluator_registry() -> Any:
    """Return an EvaluatorRegistry populated with default and starter evaluators."""
    registry = get_default_evaluator_registry()
    for name, evaluator in CUSTOM_EVALUATOR_BINDINGS.items():
        registry.register(name, evaluator)
    return registry


def get_starter_rule_registry() -> RuleRegistry:
    """Return a deterministic RuleRegistry loaded and validated with all starter migration rules."""
    evaluators = build_starter_evaluator_registry()
    return RuleRegistry(rules=STARTER_RULES, evaluators=evaluators)
