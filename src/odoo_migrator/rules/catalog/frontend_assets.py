"""Frontend asset migration rules: OWL 2, JavaScript RPC, POS Registries, OWL QWeb XML, and SCSS."""

from pathlib import Path
from typing import Any

from odoo_migrator.domain.enums import Confidence, FixPolicy, FixRisk, Impact, Scope
from odoo_migrator.migration_knowledge.scss_knowledge import (
    BOOTSTRAP4_REMOVED_MIXINS,
    get_removed_odoo_scss_mixins,
    get_removed_odoo_scss_variables,
)
from odoo_migrator.migration_knowledge.versioned_knowledge import (
    get_asset_bundle_remaps,
    get_removed_asset_bundles,
)
from odoo_migrator.rules.evaluation import (
    EvaluationState,
    EvidenceResolution,
    EvidenceState,
    RuleEvaluationResult,
)
from odoo_migrator.rules.registry import EvidenceRequirement, RuleDefinition, RuleLifecycle
from odoo_migrator.target_index.builder import TargetSourceIndex


def _eval_js_missing_odoo_module(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match ES module .js files missing /** @odoo-module **/ pragma in Odoo 17."""
    if observation.kind != "JS_MISSING_ODOO_MODULE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_MISSING_ODOO_MODULE observation.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            "JavaScript file uses ES module syntax (import/export) without a '/** @odoo-module **/' comment; "
            "Odoo 17's JS transpiler skips transpilation and fails in the browser with SyntaxError."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="ES import/export detected without @odoo-module pragma.",
                details={"file": observation.file},
            ),
        ),
    )


JS17_MISSING_ODOO_MODULE = RuleDefinition(
    rule_id="JS17-MISSING-ODOO-MODULE-001",
    title="ES module JavaScript file missing '/** @odoo-module **/' header in Odoo 17",
    explanation=(
        "In Odoo 17, odoo.tools.js_transpiler only transpiles ES module JavaScript files that begin with a "
        "'/** @odoo-module **/' comment. Omitting it causes browser SyntaxError on import/export statements."
    ),
    suggestion="Add '/** @odoo-module **/' at the top of the JavaScript file.",
    observation_kinds=("JS_MISSING_ODOO_MODULE",),
    packs=("16_to_17", "target_17"),
    from_min=14,
    from_max=17,
    to_min=17,
    to_max=17,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="js_missing_odoo_module",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_missing_odoo_module.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_module.js",),
)


def _eval_js_patch_signature(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match legacy 3-argument patch(target, 'patch_name', { ... }) calls removed in Odoo 17+."""
    if observation.kind != "JS_PATCH_LEGACY_3ARG":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_PATCH_LEGACY_3ARG observation.")
    data = observation.data or {}
    target_version = int(context.get("target_version") or 19)
    patch_name = data.get("patch_name") or ""
    has_this_super = bool(data.get("has_this_super"))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"Legacy 3-argument patch(..., {patch_name}, {{...}}) throws an Error at boot in Odoo {target_version}; "
            "the string patchName argument was removed in Odoo 17+ (use 2-argument patch(objToPatch, extension))."
        ),
        target_context={
            "patch_name": patch_name,
            "has_this_super": has_this_super,
            "fix_policy": FixPolicy.MANUAL if has_this_super else FixPolicy.SAFE_AUTO,
            "fix_risk": FixRisk.SEMANTIC if has_this_super else FixRisk.MECHANICAL,
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"3-argument patch() call with patchName {patch_name} detected.",
                details=dict(data),
            ),
        ),
    )


JS17_PATCH_SIGNATURE = RuleDefinition(
    rule_id="JS17-PATCH-SIGNATURE-001",
    title="Removed 3-argument patch(obj, 'patchName', {...}) signature in Odoo 17+",
    explanation=(
        "Since Odoo 17, @web/core/utils/patch accepts only two arguments: patch(objToPatch, extension). "
        "Passing a string patchName as the second argument immediately throws an Error at webclient startup."
    ),
    suggestion="Remove the string patchName second argument: patch(Target.prototype, { ... }).",
    observation_kinds=("JS_PATCH_LEGACY_3ARG",),
    packs=("common", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="js_patch_signature",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_patch_3arg.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_module.js",),
)


def _eval_js_patch_this_super(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match legacy this._super(...) calls inside ES module / OWL patch files in Odoo 17+."""
    if observation.kind != "JS_ES_THIS_SUPER":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_ES_THIS_SUPER observation.")
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"ES module uses legacy 'this._super(...)', which is undefined in Odoo {target_version} "
            "patch() extensions and OWL classes; use native 'super.methodName(...arguments)' instead."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Call to 'this._super(...)' inside ES module.",
                details={"file": observation.file},
            ),
        ),
    )


JS17_PATCH_THIS_SUPER = RuleDefinition(
    rule_id="JS17-PATCH-THIS-SUPER-001",
    title="Legacy 'this._super(...)' inside ES module / OWL patch in Odoo 17+",
    explanation=(
        "In Odoo 17+, @web/core/utils/patch sets the prototype chain for native JavaScript 'super' property "
        "access and no longer injects 'this._super'. Calling 'this._super(...)' throws TypeError at runtime."
    ),
    suggestion="Replace 'this._super(...arguments)' with 'super.<methodName>(...arguments)' using object method shorthand.",
    observation_kinds=("JS_ES_THIS_SUPER",),
    packs=("common", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="js_patch_this_super",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_patch_this_super.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_module.js",),
)


def _eval_js_legacy_rpc_query(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed web.rpc / web.ajax / this._rpc calls in Odoo 17+."""
    if observation.kind != "JS_LEGACY_RPC":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_LEGACY_RPC observation.")
    target_version = int(context.get("target_version") or 19)
    call_tok = (observation.data or {}).get("call") or "rpc.query"
    rpc_replacement = (
        "useService('orm') or import { rpc } from '@web/core/network/rpc'"
        if target_version >= 18
        else "useService('orm') or useService('rpc')"
    )
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"Legacy frontend RPC call '{call_tok}(...)' was removed in Odoo {target_version}; "
            f"migrate to {rpc_replacement}."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Call to removed legacy RPC helper '{call_tok}'.",
                details={"call": call_tok},
            ),
        ),
    )


JS17_LEGACY_RPC_QUERY = RuleDefinition(
    rule_id="JS17-LEGACY-RPC-QUERY-001",
    title="Removed legacy frontend RPC helper (rpc.query / ajax.jsonRpc / this._rpc)",
    explanation=(
        "Legacy 'web.rpc' (rpc.query), 'web.ajax' (ajax.jsonRpc / ajax.rpc), and Widget 'this._rpc' were "
        "removed in Odoo 17+. Model calls must use the 'orm' service, and route calls use 'rpc'."
    ),
    suggestion="Use useService('orm') for model methods, or rpc() (@web/core/network/rpc in Odoo 18+, useService('rpc') in Odoo 17) for routes.",
    observation_kinds=("JS_LEGACY_RPC",),
    packs=("common", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="js_legacy_rpc_query",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_legacy_rpc.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_module.js",),
)


def _eval_js_removed_rpc_service(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed useService('rpc') and '@web/core/network/rpc_service' imports in Odoo 18+."""
    if observation.kind != "JS_REMOVED_RPC_SERVICE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_REMOVED_RPC_SERVICE observation.")
    target_version = int(context.get("target_version") or 19)
    kind = (observation.data or {}).get("kind") or "useService"
    detail_msg = (
        "useService('rpc')"
        if kind == "useService"
        else "import from '@web/core/network/rpc_service'"
    )
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"{detail_msg} was removed in Odoo {target_version}; import the standalone "
            "`rpc` function from '@web/core/network/rpc' instead."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Removed Odoo 18+ RPC service usage ({detail_msg}) detected.",
                details={"kind": kind},
            ),
        ),
    )


JS18_REMOVED_RPC_SERVICE = RuleDefinition(
    rule_id="JS18-REMOVED-RPC-SERVICE-001",
    title="Removed 'rpc' service and '@web/core/network/rpc_service' in Odoo 18+",
    explanation=(
        "In Odoo 18 and 19, the OWL 'rpc' service (useService('rpc')) and '@web/core/network/rpc_service' "
        "module were removed and replaced by the standalone function `import { rpc } from '@web/core/network/rpc'`."
    ),
    suggestion="Import `{ rpc } from '@web/core/network/rpc'` and call `rpc(route, params)` directly.",
    observation_kinds=("JS_REMOVED_RPC_SERVICE",),
    packs=("common", "17_to_18", "18_to_19", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="js_removed_rpc_service",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_removed_rpc_service.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_module.js",),
)


def _eval_js_pos_registries(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed point_of_sale.Registries usage in Odoo 17+."""
    if observation.kind != "JS_POS_REGISTRIES":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_POS_REGISTRIES observation.")
    target_version = int(context.get("target_version") or 19)
    sym = (observation.data or {}).get("symbol") or "Registries"
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"POS '{sym}' was removed in Odoo {target_version}; Point of Sale in Odoo 17+ uses standard "
            "OWL 2 components and `patch(ComponentOrModel.prototype, { ... })`."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Removed POS Registries API '{sym}' detected.",
                details={"symbol": sym},
            ),
        ),
    )


JS17_POS_REGISTRIES = RuleDefinition(
    rule_id="JS17-POS-REGISTRIES-001",
    title="Removed Point of Sale 'Registries' API in Odoo 17+",
    explanation=(
        "In Odoo 17+, 'point_of_sale.Registries' (Registries.Component.extend/add and Registries.Model.extend) "
        "was completely removed. POS screens/widgets are standard OWL 2 components extended via @web/core/utils/patch."
    ),
    suggestion="Migrate Registries.Component.extend / Registries.Model.extend to ES module imports and patch(Target.prototype, {...}).",
    observation_kinds=("JS_POS_REGISTRIES",),
    packs=("common", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="js_pos_registries",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_pos_registries.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_module.js",),
)


def _eval_js_owl1_removed_api(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed OWL 1 APIs (owl.hooks, owl.tags, QWeb.registerComponent)."""
    if observation.kind != "JS_OWL1_REMOVED_API":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_OWL1_REMOVED_API observation.")
    target_version = int(context.get("target_version") or 19)
    sym = (observation.data or {}).get("symbol") or "owl.hooks"
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"OWL 1 API '{sym}' was removed in OWL 2 (Odoo 16–{target_version}); "
            "import hooks/xml directly from '@odoo/owl' and declare static components = {{ ... }}."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Removed OWL 1 symbol '{sym}' detected.",
                details={"symbol": sym},
            ),
        ),
    )


JS17_OWL1_REMOVED_API = RuleDefinition(
    rule_id="JS17-OWL1-REMOVED-API-001",
    title="Removed OWL 1 API (owl.hooks / owl.tags / QWeb.registerComponent)",
    explanation=(
        "OWL 2 (Odoo 16+) removed the 'owl.hooks' namespace, 'owl.tags.xml' tagged template helper, and "
        "'QWeb.registerComponent'. Hooks and `xml` are exported directly from '@odoo/owl'."
    ),
    suggestion="Import `{ Component, useState, onMounted, xml } from '@odoo/owl'` and declare subcomponents in `static components`.",
    observation_kinds=("JS_OWL1_REMOVED_API",),
    packs=("common", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="js_owl1_removed_api",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_owl1_hooks.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_module.js",),
)


def _eval_xml_owl_missing_inherit_mode(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match OWL <t t-inherit='...'> templates missing mandatory t-inherit-mode."""
    if observation.kind != "OWL_TEMPLATE_MISSING_INHERIT_MODE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an OWL_TEMPLATE_MISSING_INHERIT_MODE observation.")
    data = observation.data or {}
    t_inh = data.get("t_inherit") or ""
    t_name = data.get("t_name")
    target_version = int(context.get("target_version") or 19)
    suggested_mode = "primary" if (t_name and t_name != t_inh) else "extension"
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"OWL template inheriting '{t_inh}' omits mandatory 't-inherit-mode' attribute in Odoo {target_version}; "
            f"specify t-inherit-mode='{suggested_mode}' ('extension' for in-place patch, 'primary' for child template)."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"<t t-inherit='{t_inh}'> lacks 't-inherit-mode'.",
                details=dict(data),
            ),
        ),
    )


XML17_OWL_MISSING_INHERIT_MODE = RuleDefinition(
    rule_id="XML17-OWL-MISSING-INHERIT-MODE-001",
    title="OWL template with t-inherit missing mandatory 't-inherit-mode' attribute",
    explanation=(
        "Odoo's OWL template inheritance processor requires 't-inherit-mode=\"extension\"' (when patching a "
        "parent template globally) or 't-inherit-mode=\"primary\"' (when deriving a new standalone template) "
        "whenever 't-inherit' is used."
    ),
    suggestion="Add t-inherit-mode='extension' or t-inherit-mode='primary' to the <t t-inherit='...'> element.",
    observation_kinds=("OWL_TEMPLATE_MISSING_INHERIT_MODE",),
    packs=("common", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="xml_owl_missing_inherit_mode",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_owl_template_legacy.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_kanban_card.xml",),
)


def _eval_xml_qweb_t_raw(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed OWL 2 / deprecated QWeb t-raw directive."""
    if observation.kind != "QWEB_RAW":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a QWEB_RAW observation.")
    data = observation.data or {}
    expr = data.get("t-raw") or ""
    in_owl = bool(data.get("in_owl_templates"))
    target_version = int(context.get("target_version") or 19)
    reason_msg = (
        f"OWL 2 removed 't-raw' ({expr!r}); in Odoo {target_version}, use 't-out' and wrap trusted HTML in markup(...)."
        if in_owl
        else f"Directive t-raw={expr!r} is deprecated in Odoo {target_version}; replace with t-out (wrapping trusted HTML in markupsafe.Markup if needed)."
    )
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=reason_msg,
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Obsolete directive t-raw={expr!r} detected.",
                details=dict(data),
            ),
        ),
    )


XML17_QWEB_T_RAW = RuleDefinition(
    rule_id="XML17-QWEB-T-RAW-001",
    title="Removed/deprecated 't-raw' directive in OWL and QWeb templates (use 't-out')",
    explanation=(
        "OWL 2 completely removed 't-raw', and server-side ir.qweb deprecated 't-raw' due to XSS risks. "
        "Use 't-out' instead, wrapping trusted HTML explicitly in `markup(...)` (OWL) or `markupsafe.Markup(...)` (Python)."
    ),
    suggestion="Replace 't-raw' with 't-out' and verify whether the expression requires explicit Markup wrapping.",
    observation_kinds=("QWEB_RAW",),
    packs=("common", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="xml_qweb_t_raw",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_owl_template_legacy.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_kanban_card.xml",),
)


def _eval_scss_removed_odoo_symbol(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match SCSS references to removed Odoo core $o-* variables or @include o-* mixins."""
    target_version = int(context.get("target_version") or 19)
    data = observation.data or {}
    name = data.get("name") or ""

    if observation.kind == "SCSS_VAR_REF":
        if name in (context.get("project_scss_variables") or ()):
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Variable is defined in custom project.")
        removed_vars = get_removed_odoo_scss_variables(target_version)
        since = removed_vars.get(name)
        if since is not None:
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason=(
                    f"SCSS variable '{name}' was removed in Odoo {since} and breaks asset bundle compilation "
                    f"in Odoo {target_version}."
                ),
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason=f"Stylesheet references removed Odoo SCSS variable '{name}'.",
                        details={"symbol": name, "kind": "variable", "removed_in": since},
                    ),
                ),
            )
    elif observation.kind == "SCSS_MIXIN_INCLUDE":
        if name in (context.get("project_scss_mixins") or ()):
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Mixin is defined in custom project.")
        removed_mixins = get_removed_odoo_scss_mixins(target_version)
        since = removed_mixins.get(name)
        if since is not None:
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason=(
                    f"SCSS mixin '@include {name}' was removed in Odoo {since} and breaks asset bundle compilation "
                    f"in Odoo {target_version}."
                ),
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason=f"Stylesheet includes removed Odoo SCSS mixin '{name}'.",
                        details={"symbol": name, "kind": "mixin", "removed_in": since},
                    ),
                ),
            )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a removed Odoo SCSS variable or mixin.")


SCSS17_REMOVED_ODOO_SYMBOL = RuleDefinition(
    rule_id="SCSS17-REMOVED-ODOO-SYMBOL-001",
    title="Stylesheet references removed Odoo '$o-*' SCSS variable or 'o-*' mixin",
    explanation=(
        "Referencing a removed Odoo core SCSS variable or mixin causes LibSass compilation of "
        "web.assets_backend / web.assets_frontend to fail with an Undefined variable/mixin error."
    ),
    suggestion="Replace the removed Odoo SCSS variable/mixin with current Bootstrap 5 / Odoo CSS variables or standard CSS.",
    observation_kinds=("SCSS_VAR_REF", "SCSS_MIXIN_INCLUDE"),
    packs=("common", "16_to_17", "17_to_18", "18_to_19", "target_17", "target_18", "target_19"),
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
    evaluator_id="scss_removed_odoo_symbol",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/scss_legacy_odoo.scss",),
    negative_fixtures=("tests/fixtures/negative/scss_clean.scss",),
)


def _eval_scss_bootstrap4_mixin(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed Bootstrap 4 SCSS mixins (@include hover-focus, sr-only, float-left, etc.)."""
    if observation.kind != "SCSS_MIXIN_INCLUDE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an SCSS_MIXIN_INCLUDE observation.")
    name = (observation.data or {}).get("name") or ""
    if name in (context.get("project_scss_mixins") or ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Mixin is defined in custom project.")
    remediation = BOOTSTRAP4_REMOVED_MIXINS.get(name)
    if remediation:
        target_version = int(context.get("target_version") or 19)
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Bootstrap 4 SCSS mixin '@include {name}' is absent in Bootstrap 5 (Odoo {target_version}). {remediation}",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Stylesheet includes removed Bootstrap 4 mixin '{name}'.",
                    details={"mixin": name, "remediation": remediation},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a removed Bootstrap 4 SCSS mixin.")


SCSS17_BOOTSTRAP4_MIXIN = RuleDefinition(
    rule_id="SCSS17-BOOTSTRAP4-MIXIN-001",
    title="Removed Bootstrap 4 SCSS mixin (@include hover-focus / sr-only / float-left)",
    explanation=(
        "Odoo 16+ upgraded to Bootstrap 5.1+, which removed legacy Bootstrap 4 SCSS mixins such as "
        "hover-focus, plain-hover-focus, sr-only, float-left, float-right, text-hide, and form-control-focus."
    ),
    suggestion="Replace removed Bootstrap 4 mixins with standard CSS pseudo-classes (:hover, :focus) or Bootstrap 5 mixins (@include visually-hidden).",
    observation_kinds=("SCSS_MIXIN_INCLUDE",),
    packs=("common", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="scss_bootstrap4_mixin",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/scss_legacy_odoo.scss",),
    negative_fixtures=("tests/fixtures/negative/scss_clean.scss",),
)


def _eval_manifest_pos_assets_bundle(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match legacy 'point_of_sale.assets' bundle key in __manifest__.py['assets'] renamed in Odoo 17+."""
    if observation.kind != "MANIFEST_ASSETS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MANIFEST_ASSETS observation.")
    assets = (observation.data or {}).get("value")
    if not isinstance(assets, dict) or not assets:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Manifest 'assets' is empty or not a dict.")

    target_version = int(context.get("target_version") or 19)
    remaps = get_asset_bundle_remaps(target_version)
    items: list[dict[str, Any]] = []
    for old_bundle, new_bundle in remaps.items():
        if old_bundle not in assets:
            continue
        collision = new_bundle in assets
        items.append({
            "key": old_bundle,
            "old_bundle": old_bundle,
            "new_bundle": new_bundle,
            "fix_policy": FixPolicy.MANUAL if collision else FixPolicy.SAFE_AUTO,
            "fix_risk": FixRisk.SEMANTIC if collision else FixRisk.MECHANICAL,
            "message": (
                f"Manifest 'assets' declares removed POS bundle '{old_bundle}', which is silently ignored in Odoo {target_version}; "
                f"rename it to '{new_bundle}'."
            ),
            "reason": f"Manifest 'assets' uses legacy POS bundle '{old_bundle}' instead of '{new_bundle}'.",
        })
    if not items:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No remappable legacy POS asset bundle found.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Manifest 'assets' declares legacy POS bundle '{items[0]['old_bundle']}'.",
        items=tuple(items),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Legacy POS asset bundle key detected in __manifest__.py['assets'].",
                details={"bundles": [it["old_bundle"] for it in items]},
            ),
        ),
    )


MAN17_POS_ASSETS_BUNDLE = RuleDefinition(
    rule_id="MAN17-POS-ASSETS-BUNDLE-001",
    title="Renamed Point of Sale asset bundle 'point_of_sale.assets' in __manifest__.py",
    explanation=(
        "In Odoo 17+, 'point_of_sale.assets' was renamed to 'point_of_sale._assets_pos'. "
        "Files declared under 'point_of_sale.assets' are silently ignored and never loaded in the POS UI."
    ),
    suggestion="Rename 'point_of_sale.assets' to 'point_of_sale._assets_pos' in __manifest__.py['assets'].",
    observation_kinds=("MANIFEST_ASSETS",),
    packs=("common", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="manifest_pos_assets_bundle",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/manifest_pos_assets_legacy.py",),
    negative_fixtures=("tests/fixtures/negative/manifest_valid_version.py",),
)


def _eval_manifest_removed_asset_bundle(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed core asset bundles (e.g. web.assets_common, web_editor.assets_wysiwyg) in __manifest__.py['assets']."""
    if observation.kind != "MANIFEST_ASSETS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MANIFEST_ASSETS observation.")
    assets = (observation.data or {}).get("value")
    if not isinstance(assets, dict) or not assets:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Manifest 'assets' is empty or not a dict.")

    target_version = int(context.get("target_version") or 19)
    removed_bundles = get_removed_asset_bundles(target_version)
    items: list[dict[str, Any]] = []
    for bundle_name in assets:
        if not isinstance(bundle_name, str) or bundle_name not in removed_bundles:
            continue
        remediation, since = removed_bundles[bundle_name]
        items.append({
            "key": bundle_name,
            "bundle": bundle_name,
            "removed_in": since,
            "message": remediation,
            "suggestion": remediation,
            "reason": f"Manifest 'assets' declares removed Odoo {since}+ bundle '{bundle_name}'.",
        })
    if not items:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No removed core asset bundles found.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Manifest 'assets' references removed Odoo asset bundle(s): {[it['bundle'] for it in items]}.",
        items=tuple(items),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Manifest 'assets' declares removed core asset bundle(s).",
                details={"removed_bundles": [it["bundle"] for it in items]},
            ),
        ),
    )


MAN17_REMOVED_ASSET_BUNDLE = RuleDefinition(
    rule_id="MAN17-REMOVED-ASSET-BUNDLE-001",
    title="Manifest 'assets' declares removed Odoo asset bundle (e.g. web.assets_common)",
    explanation=(
        "Declaring assets under a removed Odoo core bundle (such as 'web.assets_common' in Odoo 17+, "
        "'web_editor.assets_legacy_wysiwyg' in Odoo 18+, or 'web_editor.assets_wysiwyg' in Odoo 19) causes "
        "Odoo to silently skip loading all JS/SCSS/XML files in that bundle."
    ),
    suggestion="Move the asset entries into the active target bundle ('web.assets_backend', 'web.assets_frontend', etc.).",
    observation_kinds=("MANIFEST_ASSETS",),
    packs=("common", "16_to_17", "17_to_18", "18_to_19", "target_17", "target_18", "target_19"),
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
    evaluator_id="manifest_removed_asset_bundle",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/manifest_removed_asset_bundle.py",),
    negative_fixtures=("tests/fixtures/negative/manifest_valid_version.py",),
)


def _extract_local_exact_asset_paths(module_name: str, entries: Any) -> list[tuple[str, str]]:
    """Return (declared_entry, module_relative_path) for exact non-glob asset files belonging to `module_name`."""
    out: list[tuple[str, str]] = []
    if not isinstance(entries, (list, tuple)):
        return out
    for entry in entries:
        raw_path: str | None = None
        if isinstance(entry, str):
            raw_path = entry
        elif isinstance(entry, (tuple, list)) and entry:
            op = entry[0]
            if op in ("prepend", "append") and len(entry) >= 2 and isinstance(entry[1], str):
                raw_path = entry[1]
            elif op in ("before", "after", "replace") and len(entry) >= 3 and isinstance(entry[2], str):
                raw_path = entry[2]
        if not raw_path or raw_path.startswith(("!", "http://", "https://", "//", "/web/")):
            continue
        if any(ch in raw_path for ch in ("*", "?", "[")):
            continue
        clean = raw_path.lstrip("/")
        prefix = f"{module_name}/"
        if clean.startswith(prefix):
            rel = clean[len(prefix):]
        elif clean.startswith("static/"):
            rel = clean
        else:
            continue
        if rel:
            out.append((raw_path, rel))
    return out


def _eval_manifest_missing_asset_path(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match exact local asset paths declared in __manifest__.py['assets'] that do not exist on disk."""
    if observation.kind != "MANIFEST_ASSETS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MANIFEST_ASSETS observation.")
    assets = (observation.data or {}).get("value")
    if not isinstance(assets, dict) or not assets:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Manifest 'assets' is empty or not a dict.")

    module_roots = context.get("module_roots") or {}
    mod_root = module_roots.get(observation.module)
    if mod_root is None:
        manifest_path = Path(str(observation.file))
        if manifest_path.is_absolute() and manifest_path.exists():
            mod_root = manifest_path.parent
    if mod_root is None or not Path(mod_root).is_dir():
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Module root directory unavailable for filesystem check.")

    root_path = Path(mod_root).resolve()
    missing_items: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for bundle_name, entries in assets.items():
        for declared, rel_path in _extract_local_exact_asset_paths(observation.module, entries):
            candidate = (root_path / rel_path).resolve()
            if not candidate.is_relative_to(root_path) or not candidate.is_file():
                item_key = f"{bundle_name}:{declared}"
                if item_key in seen_keys:
                    continue
                seen_keys.add(item_key)
                missing_items.append({
                    "key": item_key,
                    "bundle": str(bundle_name),
                    "asset_path": declared,
                    "message": (
                        f"Manifest 'assets' bundle '{bundle_name}' references '{declared}', "
                        f"which does not exist at '{observation.module}/{rel_path}'."
                    ),
                    "reason": f"Asset file '{declared}' declared in '{bundle_name}' is missing on disk.",
                })
    if not missing_items:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="All exact local asset files exist on disk.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Manifest 'assets' references {len(missing_items)} missing local asset file(s).",
        items=tuple(missing_items),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Exact local asset file declared in __manifest__.py['assets'] is missing on disk.",
                details={"missing_assets": [it["asset_path"] for it in missing_items]},
            ),
        ),
    )


MAN17_MISSING_ASSET_PATH = RuleDefinition(
    rule_id="MAN17-MISSING-ASSET-PATH-001",
    title="Manifest 'assets' references non-existent local file path",
    explanation=(
        "An exact file path declared in __manifest__.py['assets'] does not exist in the module directory. "
        "Odoo's AssetsBundle raises AssetError / MissingAsset when compiling the bundle."
    ),
    suggestion="Remove the stale entry from __manifest__.py['assets'] or restore/correct the file path.",
    observation_kinds=("MANIFEST_ASSETS",),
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
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="manifest_missing_asset_path",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/manifest_missing_asset/__manifest__.py",),
    negative_fixtures=("tests/fixtures/negative/manifest_valid_version.py",),
)


def _eval_xml_legacy_asset_template(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match Odoo <=14 XML templates inheriting web.assets_backend/frontend to inject <script>/<link> tags."""
    if observation.kind != "XML_LEGACY_ASSET_TEMPLATE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_LEGACY_ASSET_TEMPLATE observation.")
    data = observation.data or {}
    inh = data.get("inherit_id") or "web.assets_backend"
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"XML template inherits '{inh}' to inject <script>/<link> tags (Odoo <=14 pattern); "
            f"in Odoo {target_version}, declare asset files under __manifest__.py['assets'] and remove the XML asset template."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Legacy XML asset injection template inheriting '{inh}' detected.",
                details=dict(data),
            ),
        ),
    )


XML15_LEGACY_ASSET_TEMPLATE = RuleDefinition(
    rule_id="XML15-LEGACY-ASSET-TEMPLATE-001",
    title="Legacy Odoo <=14 XML asset template (<template inherit_id='web.assets_backend'>)",
    explanation=(
        "Since Odoo 15+, frontend JS/SCSS/CSS assets are no longer registered by inheriting XML templates "
        "such as 'web.assets_backend', 'web.assets_frontend', 'web.assets_common', or 'point_of_sale.assets'. "
        "Assets must be declared in the 'assets' dictionary of __manifest__.py."
    ),
    suggestion="Move all <script> and <link> paths into __manifest__.py['assets'] and remove this XML template (and its 'data' entry).",
    observation_kinds=("XML_LEGACY_ASSET_TEMPLATE",),
    packs=("common", "14_to_15", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="xml_legacy_asset_template",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_legacy_asset_template.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_list_view.xml",),
)


def _eval_js_web_editor_import(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match imports from removed '@web_editor/...' module in Odoo 19."""
    if observation.kind != "JS_WEB_EDITOR_IMPORT":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_WEB_EDITOR_IMPORT observation.")
    spec = (observation.data or {}).get("module_spec") or "@web_editor"
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"JavaScript imports removed module '{spec}'; in Odoo 19, 'web_editor' was replaced by "
            "'html_editor' ('@html_editor/...')."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Import of removed Odoo 19 module '{spec}' detected.",
                details={"module_spec": spec},
            ),
        ),
    )


JS19_REMOVED_WEB_EDITOR_IMPORT = RuleDefinition(
    rule_id="JS19-REMOVED-WEB-EDITOR-IMPORT-001",
    title="JavaScript imports removed '@web_editor/...' module in Odoo 19",
    explanation=(
        "In Odoo 19, the 'web_editor' addon was removed and replaced by the OWL-based 'html_editor' addon. "
        "Any import from '@web_editor/...' or 'web_editor.*' fails to resolve at asset bundle load."
    ),
    suggestion="Migrate editor customizations to '@html_editor/...' plugins/components and update manifest 'depends' to 'html_editor'.",
    observation_kinds=("JS_WEB_EDITOR_IMPORT",),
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
    evaluator_id="js_web_editor_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_web_editor_import.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_module.js",),
)


def _eval_js_field_registry_component(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match Odoo 16 registry.category('fields'|'views'|'view_widgets').add('...', ComponentClass) calls."""
    if observation.kind != "JS_REGISTRY_DIRECT_CLASS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_REGISTRY_DIRECT_CLASS observation.")
    data = observation.data or {}
    cat = data.get("category") or "fields"
    key = data.get("key") or ""
    cls_name = data.get("class_name") or "Component"
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"registry.category('{cat}').add('{key}', {cls_name}) passes Component class '{cls_name}' directly; "
            f"in Odoo {target_version}, '{cat}' registry entries must be descriptor objects `{{ component: {cls_name}, ... }}`."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Direct class registration in registry.category('{cat}') detected.",
                details=dict(data),
            ),
        ),
    )


JS17_FIELD_REGISTRY_COMPONENT = RuleDefinition(
    rule_id="JS17-FIELD-REGISTRY-COMPONENT-001",
    title="Direct Component class passed to registry.category('fields'|'views'|'view_widgets').add() in Odoo 17+",
    explanation=(
        "In Odoo 16, field and view widgets registered their OWL Component class directly in "
        "registry.category('fields').add(name, MyField). Since Odoo 17, the registry requires a descriptor "
        "object `{ component: MyField, supportedTypes: [...], extractProps: ... }`."
    ),
    suggestion="Wrap the Component class in a descriptor object `{ component: MyComponent, ... }` before calling `.add(...)`.",
    observation_kinds=("JS_REGISTRY_DIRECT_CLASS",),
    packs=("common", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="js_field_registry_component",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_field_registry_class.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_import.js",),
)


def _eval_js_arch_parse_boolean(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed archParseBoolean(...) calls in Odoo 18+."""
    if observation.kind != "JS_ARCH_PARSE_BOOLEAN":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a JS_ARCH_PARSE_BOOLEAN observation.")
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"archParseBoolean(...) was removed in Odoo {target_version}; import and call "
            "`exprToBoolean` from '@web/core/utils/strings' instead."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Removed helper 'archParseBoolean(...)' detected.",
                details={"helper": "archParseBoolean", "replacement": "exprToBoolean"},
            ),
        ),
    )


JS18_ARCH_PARSE_BOOLEAN = RuleDefinition(
    rule_id="JS18-ARCH-PARSE-BOOLEAN-001",
    title="Removed 'archParseBoolean' helper in Odoo 18+ (replaced by 'exprToBoolean')",
    explanation=(
        "In Odoo 18 and 19, `archParseBoolean` (formerly in '@web/views/utils') was removed and replaced "
        "by `exprToBoolean` in '@web/core/utils/strings'."
    ),
    suggestion="Replace `archParseBoolean(...)` with `import { exprToBoolean } from '@web/core/utils/strings'`.",
    observation_kinds=("JS_ARCH_PARSE_BOOLEAN",),
    packs=("common", "17_to_18", "18_to_19", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="js_arch_parse_boolean",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/js_arch_parse_boolean.js",),
    negative_fixtures=("tests/fixtures/negative/js_es_module.js",),
)


def _eval_xml_owl_legacy_slot_passing(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match OWL 1 <ChildComponent><t t-slot='name'>...</t></ChildComponent> slot passing."""
    if observation.kind != "OWL_LEGACY_SLOT_PASSING":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an OWL_LEGACY_SLOT_PASSING observation.")
    data = observation.data or {}
    comp = data.get("component_tag") or "Component"
    slot_name = data.get("slot_name") or "default"
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"OWL template passes slot '{slot_name}' to <{comp}> using OWL 1 `<t t-slot='{slot_name}'>`; "
            f"in OWL 2 (Odoo {target_version}), use `<t t-set-slot='{slot_name}'>` when filling a child component slot."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Direct `<t t-slot='{slot_name}'>` content inside `<{comp}>` detected.",
                details=dict(data),
            ),
        ),
    )


XML17_OWL_LEGACY_SLOT_PASSING = RuleDefinition(
    rule_id="XML17-OWL-LEGACY-SLOT-PASSING-001",
    title="OWL 1 '<t t-slot=\"...\">' used inside child component instead of OWL 2 '<t t-set-slot=\"...\">'",
    explanation=(
        "In OWL 1, passing content into a child component's named slot used `<Child><t t-slot='header'>...</t></Child>`. "
        "In OWL 2 (Odoo 16+), `<t t-slot>` only renders an outlet of the current component, while passing content "
        "to a child component requires `<t t-set-slot='header'>`."
    ),
    suggestion="Replace `<t t-slot='...'>` with `<t t-set-slot='...'>` when passing slot content to a child component.",
    observation_kinds=("OWL_LEGACY_SLOT_PASSING",),
    packs=("common", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="xml_owl_legacy_slot_passing",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_owl_legacy_slot.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_kanban_card.xml",),
)
