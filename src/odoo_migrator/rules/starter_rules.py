"""Phase 4 verified starter migration rules for Odoo 16→19.

Every rule here is independently derived from the Phase 4 plan's Step 4 categories
and verified against the local Odoo 19 target source. No rules are copied from
any legacy migration script.

Rule ID convention: {LANG}{VERSION}-{CATEGORY}-{SUBCATEGORY}-{SEQ}
"""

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


def _hasclass(context: Any, *cls: str) -> bool:
    """Check if the context node has all given CSS classes (Odoo XPath extension)."""
    node = getattr(context, "context_node", None)
    if node is None or not hasattr(node, "attrib"):
        return False
    node_classes = set((node.attrib.get("class") or "").split())
    return node_classes.issuperset(cls)


try:
    _xpath_utils = etree.FunctionNamespace(None)
    _xpath_utils["hasclass"] = _hasclass
except Exception:
    pass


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


def _eval_decimal_precision_import(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match imports of removed decimal_precision module."""
    data = observation.data or {}
    module = data.get("module") or ""
    name = data.get("name") or ""

    is_dp = False
    if observation.kind == "IMPORT" and (
        module in ("odoo.addons.decimal_precision", "decimal_precision")
        or module.startswith("odoo.addons.decimal_precision.")
    ):
        is_dp = True
    elif observation.kind == "FROM_IMPORT" and (
        (module == "odoo.addons" and name == "decimal_precision")
        or module in ("odoo.addons.decimal_precision", "decimal_precision")
        or module.startswith("odoo.addons.decimal_precision.")
    ):
        is_dp = True

    if is_dp:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="odoo.addons.decimal_precision was removed in Odoo 13+ and does not exist in Odoo 19.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Import of removed decimal_precision module.",
                    details={"module": module, "name": name},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a decimal_precision import.")


def _eval_warning_exception_import(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match imports of removed Warning exception from odoo.exceptions."""
    data = observation.data or {}
    module = data.get("module") or ""
    name = data.get("name") or ""

    is_warning = False
    if observation.kind == "FROM_IMPORT" and module == "odoo.exceptions" and name == "Warning":
        is_warning = True
    elif observation.kind == "IMPORT" and module == "odoo.exceptions.Warning":
        is_warning = True

    if is_warning:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="'Warning' was removed from odoo.exceptions in Odoo 19 (use UserError instead).",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Import of removed Warning exception from odoo.exceptions.",
                    details={"module": module, "name": name},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a Warning exception import.")


def _eval_tools_email_re_import(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match imports of symbols no longer exported from odoo.tools in Odoo 19 (e.g. email_re)."""
    data = observation.data or {}
    module = data.get("module") or ""
    name = data.get("name") or ""

    MOVED_SYMBOLS = {
        "email_re",
        "email_escape_char",
        "email_split_tuples",
        "email_addr_escapes_re",
        "mail_header_msgid_re",
    }

    if observation.kind == "FROM_IMPORT" and module == "odoo.tools" and name in MOVED_SYMBOLS:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"'{name}' is no longer exported directly from 'odoo.tools' in Odoo 19 (import from 'odoo.tools.mail' instead).",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Import of unexported '{name}' from odoo.tools.",
                    details={"module": module, "name": name},
                ),
            ),
        )
    if observation.kind == "ATTRIBUTE_ACCESS":
        base = data.get("base") or ""
        attr = data.get("attribute") or ""
        if attr in MOVED_SYMBOLS and base in ("tools", "odoo.tools"):
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason=f"'{attr}' is no longer accessible on '{base}' in Odoo 19 (use 'odoo.tools.mail.{attr}' instead).",
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason=f"Attribute access of '{attr}' on '{base}'.",
                        details={"base": base, "attribute": attr},
                    ),
                ),
            )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an unexported odoo.tools import.")


def _eval_stock_valuation_layer_model(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match MODEL_DECLARATION referencing removed model stock.valuation.layer."""
    if observation.kind != "MODEL_DECLARATION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MODEL_DECLARATION observation.")
    data = observation.data or {}
    attr = data.get("attribute")
    if attr not in ("_inherit", "_name"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an _inherit or _name attribute.")
    val = data.get("value")
    models = []
    if isinstance(val, str):
        models = [val]
    elif isinstance(val, (list, tuple)):
        models = [str(m) for m in val if isinstance(m, str)]
    if "stock.valuation.layer" in models:
        if target_index is None:
            return RuleEvaluationResult(
                state=EvaluationState.INSUFFICIENT_EVIDENCE,
                reason="Target source index unavailable; model absence cannot be confirmed.",
            )
        if target_index.has_model("stock.valuation.layer"):
            return RuleEvaluationResult(
                state=EvaluationState.NO_MATCH,
                reason="Model 'stock.valuation.layer' exists in target index.",
            )
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="Model 'stock.valuation.layer' was removed from Odoo 19 core.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Class inherits or defines removed model 'stock.valuation.layer'.",
                    details={"model": "stock.valuation.layer", "attribute": attr, "class": (observation.context or {}).get("class")},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Does not reference stock.valuation.layer.")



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


def _eval_method_clear_caches(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match deprecated/removed BaseModel.clear_caches() calls in Odoo 19."""
    if observation.kind != "CALL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CALL observation.")

    data = observation.data or {}
    callee = data.get("callee") or ""
    method = data.get("method") or ""

    if method == "clear_caches" or (callee and callee.endswith(".clear_caches")):
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="BaseModel.clear_caches() was removed in Odoo 19. Use env.registry.clear_cache() instead.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Call to removed clear_caches() method.",
                    details={"callee": callee, "method": method},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a clear_caches call.")


def _eval_payslip_contract_id(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match FUNCTION (@api.depends) or ATTRIBUTE_ACCESS on hr.payslip referencing renamed contract_id."""
    cls_ctx = observation.context or {}
    model_name = cls_ctx.get("model_name") or ""
    if model_name != "hr.payslip":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not on hr.payslip model.")

    if observation.kind == "FUNCTION":
        data = observation.data or {}
        depends = data.get("depends") or []
        if any(d == "contract_id" or d.startswith("contract_id.") for d in depends):
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason="Dependency field 'contract_id' in @api.depends was renamed to 'version_id' in Odoo 19 hr.payslip.",
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason="FUNCTION depends references renamed 'contract_id' on hr.payslip.",
                        details={"model": model_name, "function": data.get("name"), "depends": depends},
                    ),
                ),
            )

    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No contract_id reference on hr.payslip.")


def _eval_employee_contract_id(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Report contract_id references proven to belong to hr.employee in Odoo 19."""
    model_name = (observation.context or {}).get("model_name") or ""
    data = observation.data or {}
    if model_name != "hr.employee":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not on hr.employee.")

    matched = False
    details: dict[str, Any] = {"model": model_name}
    if observation.kind == "FUNCTION":
        depends = data.get("depends") or []
        matched = any(d == "contract_id" or d.startswith("contract_id.") for d in depends)
        details["depends"] = depends
    elif observation.kind == "FIELD":
        related = data.get("related") or ""
        matched = related == "contract_id" or related.startswith("contract_id.")
        details["related"] = related
    elif observation.kind == "ATTRIBUTE_ACCESS":
        matched = data.get("attribute") == "contract_id"
        details["base"] = data.get("base")
    elif observation.kind == "FIELD_PATH_ACCESS":
        matched = str(data.get("path") or "").split(".", 1)[0] == "contract_id"
        details["path"] = data.get("path")
    elif observation.kind == "DOMAIN":
        matched = "contract_id" in repr(data.get("value"))
        details["domain"] = data.get("value")

    if not matched:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No hr.employee contract_id reference.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="hr.employee.contract_id was replaced by version_id in Odoo 19.",
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="A contract_id reference is attached to hr.employee.",
            details=details,
        ),),
    )


def _eval_method_override_signature(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Compare a custom model method signature with the target model method."""
    if observation.kind != "FUNCTION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a function observation.")
    if target_index is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target index unavailable for signature comparison.")
    obs_context = observation.context or {}
    model_name = obs_context.get("model_name")
    if not model_name or obs_context.get("model_certainty") == "unknown":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Function model cannot be proven.")
    data = observation.data or {}
    method_name = data.get("name")
    source_params = list(data.get("parameters") or [])
    if not method_name or method_name.startswith("__"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an override candidate.")
    target_defs = target_index.method_definitions(model_name, method_name)
    if not target_defs:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target model has no method with this name.")
    # Exclude methods handled by dedicated safe auto-fixers from the generic manual rule
    if rule.rule_id == "PY19-METHOD-OVERRIDE-SIGNATURE-001" and (model_name, method_name) in {
        ("stock.quant", "_apply_inventory"),
        ("stock.quant", "_get_inventory_move_values"),
        ("account.report", "_get_lines"),
    }:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"{model_name}.{method_name} is handled by a specialized rule.")
    target_signatures = [list(item.parameters) for item in target_defs]
    if any(source_params == signature for signature in target_signatures):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Custom signature matches a target signature.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Method '{model_name}.{method_name}' has a custom signature different from the Odoo 19 target signature.",
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="The source override and target method signatures differ.",
            details={
                "model": model_name,
                "method": method_name,
                "source_signature": source_params,
                "target_signatures": target_signatures,
            },
        ),),
    )


def _eval_stock_quant_apply_inventory_signature(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect the Odoo 19 stock.quant inventory date parameter drift."""
    if observation.kind != "FUNCTION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a function observation.")
    obs_context = observation.context or {}
    if obs_context.get("model_name") != "stock.quant":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a stock.quant method.")
    if (observation.data or {}).get("name") != "_apply_inventory":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not _apply_inventory.")
    return _eval_method_override_signature(rule, observation, target_index, context)


def _eval_account_report_get_lines_signature(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect the Odoo 17+ account.report._get_lines warnings parameter drift."""
    if observation.kind != "FUNCTION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a function observation.")
    obs_context = observation.context or {}
    if obs_context.get("model_name") != "account.report":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an account.report method.")
    if (observation.data or {}).get("name") != "_get_lines":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not _get_lines.")
    params = list((observation.data or {}).get("parameters") or [])
    if "warnings" in params:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="_get_lines already has warnings parameter.")
    return _eval_method_override_signature(rule, observation, target_index, context)


def _eval_stock_quant_inventory_move_values_signature(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect the Odoo 19 package-argument drift in stock.quant helpers."""
    if observation.kind != "FUNCTION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a function observation.")
    obs_context = observation.context or {}
    if obs_context.get("model_name") != "stock.quant":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a stock.quant method.")
    if (observation.data or {}).get("name") != "_get_inventory_move_values":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not _get_inventory_move_values.")
    return _eval_method_override_signature(rule, observation, target_index, context)


REMOVED_OR_MOVED_METHODS: dict[str, str] = {
    "_attendance_action_change": "Review the Odoo 19 attendance action API.",
    "_prepare_reconciliation_single_partial": "Review the reconciliation API replacement.",
    "_get_inventory_move_values": "Review stock valuation move preparation APIs.",
    "_apply_inventory": "Review the Odoo 19 inventory application flow.",
    "product_price_update_before_done": "Review stock valuation price update hooks.",
    "_dynamic_lines_generator": "Review account move dynamic line generation APIs.",
}


def _eval_removed_or_moved_method(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Report known method drift only when complete target coverage proves absence."""
    if observation.kind != "FUNCTION" or target_index is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Method or target index unavailable.")
    if target_index.check_model_coverage().value != "complete_for_query":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target coverage is incomplete; method absence is unknown.")
    obs_context = observation.context or {}
    model_name = obs_context.get("model_name")
    method_name = (observation.data or {}).get("name")
    if not model_name or obs_context.get("model_certainty") == "unknown" or method_name not in REMOVED_OR_MOVED_METHODS:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a known method drift candidate.")
    exists, certainty, _ = target_index.model_has_method(model_name, method_name)
    if exists or certainty is InheritanceCertainty.UNKNOWN:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target method is present or unresolved.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Known method '{model_name}.{method_name}' is absent from the complete Odoo 19 target index.",
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="Complete target index confirms the method is absent.",
            details={"model": model_name, "method": method_name, "remediation": REMOVED_OR_MOVED_METHODS[method_name]},
        ),),
    )


REMOVED_CORE_FIELDS: dict[tuple[str, str], str] = {
    ("stock.move", "move_ids_without_package"): "Review stock move grouping/packaging APIs.",
    ("stock.rule", "group_propagation_option"): "Review procurement group propagation behavior.",
    ("stock.rule", "group_id"): "Review procurement group assignment behavior.",
    ("account.group", "parent_path"): "Review account group hierarchy fields.",
    ("sale.order", "analytic_account_id"): (
        "Odoo 19 uses analytic_distribution instead of sale.order.analytic_account_id; "
        "migrate the business logic to the distribution map."
    ),
    ("sale.order.line", "analytic_account_id"): (
        "Odoo 19 stores line analytics in analytic_distribution; "
        "replace the old account-id lookup with the appropriate distribution handling."
    ),
    ("account.move", "analytic_account_id"): (
        "Odoo 19 uses analytic_distribution instead of account.move.analytic_account_id; "
        "migrate the business logic to the distribution map."
    ),
    ("account.move.line", "analytic_account_id"): (
        "Odoo 19 stores line analytics in analytic_distribution; "
        "replace the old account-id lookup with the appropriate distribution handling."
    ),
    ("purchase.order", "analytic_account_id"): (
        "Odoo 19 uses analytic_distribution instead of purchase.order.analytic_account_id; "
        "migrate the business logic to the distribution map."
    ),
    ("purchase.order.line", "analytic_account_id"): (
        "Odoo 19 stores line analytics in analytic_distribution; "
        "replace the old account-id lookup with the appropriate distribution handling."
    ),
    ("stock.move", "stock_valuation_layer_ids"): (
        "In Odoo 19, 'stock.valuation.layer' was removed and valuation is tracked directly on 'stock.move'. "
        "Remove references to stock_valuation_layer_ids and adapt valuation queries to stock.move / account.move."
    ),
    ("product.product", "stock_valuation_layer_ids"): (
        "In Odoo 19, 'stock.valuation.layer' was removed; adapt product valuation queries."
    ),
    ("product.template", "stock_valuation_layer_ids"): (
        "In Odoo 19, 'stock.valuation.layer' was removed; adapt product valuation queries."
    ),
    ("account.account", "deprecated"): (
        "In Odoo 19, 'account.account.deprecated' was removed in favor of standard archiving ('active'). "
        "Update code checking 'account.deprecated' to check 'not account.active' (or 'active' in domain)."
    ),
}


def _eval_removed_core_field(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    if observation.kind not in ("ATTRIBUTE_ACCESS", "FIELD", "FIELD_PATH_ACCESS"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a field access or declaration.")
    data = observation.data or {}
    model = (observation.context or {}).get("model_name")
    name = data.get("attribute") or data.get("key") or data.get("name")
    resolved_owner = data.get("resolved_model") or model
    # For expressions such as ``self.order_id.analytic_account_id`` or ``line.order_id.analytic_account_id``
    # the scanner's class model is sale.order.line, while the removed field is on
    # the related sale.order record. Resolve the relation before checking the
    # removed-core-field map.
    remediation = None
    if target_index is not None and model and observation.kind == "ATTRIBUTE_ACCESS":
        base = str(data.get("base") or "")
        base_parts = [part for part in base.split(".") if part and part != "self"]
        if base_parts:
            candidates = [".".join(base_parts)]
            if len(base_parts) > 1:
                candidates.append(".".join(base_parts[1:]))
            for cand in candidates:
                resolution = target_index.resolve_field_path(model, cand)
                if resolution.status == "resolved" and resolution.resolved_models:
                    owner_cand = resolution.resolved_models[-1]
                    last_field = cand.split(".")[-1]
                    base_exists, _, base_defs = target_index.model_has_field(owner_cand, last_field)
                    base_comodels = {item.comodel for item in base_defs if item.comodel}
                    if base_exists and len(base_comodels) == 1:
                        owner_cand = next(iter(base_comodels))
                    rem = REMOVED_CORE_FIELDS.get((owner_cand, name))
                    if rem:
                        resolved_owner = owner_cand
                        remediation = rem
                        break
    if target_index is not None and model and observation.kind == "FIELD_PATH_ACCESS":
        path_parts = [part for part in str(data.get("path") or "").split(".") if part]
        for index, part in enumerate(path_parts):
            owner = model
            if index:
                prefix = ".".join(path_parts[:index])
                resolution = target_index.resolve_field_path(model, prefix)
                if resolution.status != "resolved" or not resolution.resolved_models:
                    continue
                owner = resolution.resolved_models[-1]
                base_exists, _, base_defs = target_index.model_has_field(owner, path_parts[index - 1])
                base_comodels = {item.comodel for item in base_defs if item.comodel}
                if base_exists and len(base_comodels) == 1:
                    owner = next(iter(base_comodels))
            candidate = REMOVED_CORE_FIELDS.get((owner, part))
            if candidate:
                resolved_owner, name, remediation = owner, part, candidate
                break
    if remediation is None:
        base = str(data.get("base") or "")
        if name == "analytic_account_id":
            if any(base.endswith(sfx) for sfx in ("order_id", "order", "so")):
                resolved_owner = "sale.order"
                remediation = REMOVED_CORE_FIELDS.get(("sale.order", name))
            elif any(base.endswith(sfx) for sfx in ("move_id", "invoice_id", "invoice")):
                resolved_owner = "account.move"
                remediation = REMOVED_CORE_FIELDS.get(("account.move", name))
        elif name == "stock_valuation_layer_ids":
            resolved_owner = "stock.move"
            remediation = REMOVED_CORE_FIELDS.get(("stock.move", name))
    if remediation is None:
        remediation = REMOVED_CORE_FIELDS.get((resolved_owner, name))
    if not remediation:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a known removed core field.")
    if target_index is not None:
        exists, _, _ = target_index.model_has_field(resolved_owner, name)
        if exists:
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Target field is present in target.")
    project_fields = context.get("project_fields") or {}
    if resolved_owner and name and name in project_fields.get(resolved_owner, ()):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason=f"Field '{name}' is explicitly declared on '{resolved_owner}' in custom project addons.",
        )
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"{resolved_owner}.{name} is a removed or replaced Odoo 19 core field.",
        target_context={"model": resolved_owner, "field": name, "remediation": remediation, "classification": "removed_core_field"},
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="A known removed core field is referenced on a proven model.",
            details={"model": resolved_owner, "field": name, "remediation": remediation},
        ),),
    )


ODOO19_UNKNOWN_FIELD_PARAMETERS = frozenset({
    "track_visibility", "states", "auto_join", "website_form_blacklisted",
    "password", "strin", "String",
})


def _eval_unknown_field_parameter(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a field declaration.")
    keywords = observation.data.get("keywords") or {}
    unknown = sorted(set(keywords) & ODOO19_UNKNOWN_FIELD_PARAMETERS)
    if not unknown:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No known Odoo 19-invalid field parameter.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Field uses parameter(s) not accepted by Odoo 19: {', '.join(unknown)}.",
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="The field declaration contains a known invalid Odoo 19 parameter.",
            details={"parameters": unknown, "field": observation.data.get("name")},
        ),),
    )


def _eval_inconsistent_compute_store(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a field declaration.")
    data = observation.data or {}
    keywords = data.get("keywords") or {}
    compute_name = keywords.get("compute")
    model_name = (observation.context or {}).get("model_name")
    modes = (context.get("computed_field_store_modes") or {}).get((model_name, compute_name), frozenset())
    if not isinstance(compute_name, str) or len(modes) < 2:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No mixed stored/non-stored compute group.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Compute method '{compute_name}' mixes stored and non-stored fields on {model_name}.",
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="The project defines both store=True and store=False fields using the same compute method.",
            details={"model": model_name, "compute": compute_name, "store_modes": sorted(modes)},
        ),),
    )


DIRECT_RENAMED_FIELDS: dict[tuple[str, str], str] = {
    ("stock.move.line", "qty_done"): "quantity",
    ("stock.move.line", "reserved_uom_qty"): "quantity_product_uom",
    ("stock.move", "quantity_done"): "quantity",
    ("purchase.order.line", "product_uom"): "product_uom_id",
    ("purchase.order.line", "taxes_id"): "tax_ids",
    ("sale.order.line", "product_uom"): "product_uom_id",
    ("account.move.line", "invoice_line_tax_ids"): "tax_ids",
    ("account.move", "date_invoice"): "invoice_date",
    ("account.payment", "payment_date"): "date",
    ("hr.payslip", "contract_id"): "version_id",
}


def _resolve_effective_xml_view_model(
    obs_ctx: dict[str, Any],
    context: dict[str, Any],
    target_index: TargetSourceIndex | None = None,
) -> str | None:
    """Resolve the effective model of an XML view/subview element, accounting for embedded relational subviews."""
    enclosing_field = obs_ctx.get("enclosing_field")
    if enclosing_field:
        view_model = obs_ctx.get("view_model")
        if view_model:
            return str(view_model)
        outer_model = obs_ctx.get("outer_view_model")
        if outer_model:
            project_comodels = context.get("project_field_comodels") or {}
            comodel = project_comodels.get((str(outer_model), str(enclosing_field)))
            if comodel:
                return str(comodel)
            if target_index is not None:
                exists, _, defs = target_index.model_has_field(str(outer_model), str(enclosing_field))
                comodels = {d.comodel for d in defs if d.comodel}
                if exists and len(comodels) == 1:
                    return str(next(iter(comodels)))
        return None
    view_model = obs_ctx.get("view_model")
    return str(view_model) if view_model else None


def _eval_direct_renamed_field_access(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect direct accesses to confirmed core field renames on proven models."""
    if observation.kind not in ("ATTRIBUTE_ACCESS", "DICT_ACCESS", "FIELD_PATH_ACCESS", "XML_FIELD"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a direct field access observation.")
    obs_context = observation.context or {}
    data = observation.data or {}
    model_name = (
        (data.get("resolved_model") or obs_context.get("model_name"))
        if observation.kind != "XML_FIELD"
        else _resolve_effective_xml_view_model(obs_context, context, target_index)
    )
    if not model_name or (observation.context or {}).get("model_certainty") == "unknown":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Owning model cannot be proven.")
    field_name = data.get("attribute") or data.get("key") or data.get("name")
    if observation.kind == "FIELD_PATH_ACCESS":
        field_name = str(data.get("path") or "").split(".", 1)[0]
    replacement = DIRECT_RENAMED_FIELDS.get((model_name, field_name))
    resolved_path = None
    if replacement is None and observation.kind == "FIELD_PATH_ACCESS" and target_index is not None:
        base = str(data.get("base") or "")
        base_parts = [part for part in base.split(".") if part and part != "None" and part != "self"]
        if base_parts:
            base_resolution = target_index.resolve_field_path(model_name, ".".join(base_parts))
            if base_resolution.status == "resolved" and base_resolution.resolved_models:
                owner_model = base_resolution.resolved_models[-1]
                base_exists, _, base_defs = target_index.model_has_field(owner_model, base_parts[-1])
                base_comodels = {item.comodel for item in base_defs if item.comodel}
                if base_exists and len(base_comodels) == 1:
                    owner_model = next(iter(base_comodels))
                replacement = DIRECT_RENAMED_FIELDS.get((owner_model, field_name))
                if replacement:
                    resolved_path = base_resolution
        path_parts = [part for part in str(data.get("path") or "").split(".") if part]
        for index, part in enumerate(path_parts):
            owner_model = model_name
            resolution = None
            if index:
                prefix = ".".join(path_parts[:index])
                resolution = target_index.resolve_field_path(model_name, prefix)
                if resolution.status != "resolved" or not resolution.resolved_models:
                    continue
                owner_model = resolution.resolved_models[-1]
            candidate = DIRECT_RENAMED_FIELDS.get((owner_model, part))
            if candidate:
                field_name = part
                replacement = candidate
                resolved_path = resolution
                break
    if not replacement:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No confirmed direct field rename for this model.")
    target_context = {"model": model_name, "old_field": field_name, "target_field": replacement, "classification": "renamed_core_field"}
    if resolved_path is not None:
        target_context["resolved_path"] = {
            "status": resolved_path.status,
            "resolved_models": list(resolved_path.resolved_models),
            "failed_model": resolved_path.failed_model,
            "failed_field": resolved_path.failed_field,
        }
    if target_index is not None:
        exists, certainty, definitions = target_index.model_has_field(model_name, replacement)
        provider_defs = list(definitions) + list(target_index.model_providers(model_name))
        target_context.update({
            "target_field_exists": exists,
            "target_field_certainty": certainty.value,
            "target_providers": sorted({item.location.module for item in provider_defs if item.location.module}),
        })
    declared_dependencies = sorted((context.get("project_dependencies") or {}).get(observation.module, set()))
    if declared_dependencies:
        target_context["dependency_evidence"] = {
            "addon": observation.module,
            "declared_dependencies": declared_dependencies,
            "target_providers": target_context.get("target_providers", []),
        }
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"{model_name}.{field_name} was renamed to {replacement} in Odoo 19.",
        target_context=target_context,
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="Direct access is attached to a proven core model with a confirmed field rename.",
            details={"model": model_name, "field": field_name, "replacement": replacement, "base": data.get("base"), "xml": observation.kind == "XML_FIELD"},
        ),),
    )


AMBIGUOUS_RENAMED_FIELDS: dict[str, str] = {
    "payment_date": "date",
    "invoice_line_tax_ids": "tax_ids",
    "date_invoice": "invoice_date",
}


def _eval_ambiguous_renamed_field(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Emit manual review when a legacy-looking field cannot be tied to a core model."""
    if observation.kind not in ("ATTRIBUTE_ACCESS", "DICT_ACCESS", "FIELD_PATH_ACCESS", "FIELD"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a field reference observation.")
    data = observation.data or {}
    field_name = data.get("attribute") or data.get("key") or data.get("name")
    if observation.kind == "FIELD_PATH_ACCESS":
        field_name = str(data.get("path") or "").split(".", 1)[0]
    if field_name not in AMBIGUOUS_RENAMED_FIELDS:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ambiguous legacy field.")
    model_name = data.get("resolved_model") or (observation.context or {}).get("model_name")
    if model_name in {"account.payment", "account.move.line", "account.move"}:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Model is proven and handled by the model-aware rename rule.")
    replacement = AMBIGUOUS_RENAMED_FIELDS[field_name]
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Legacy field '{field_name}' may be custom or supplied by an optional provider; its replacement cannot be assumed.",
        target_context={
            "old_field": field_name,
            "target_field": replacement,
            "classification": "custom_or_optional_provider_field",
            "model": model_name,
        },
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="Legacy field reference was found without a proven core owning model.",
            details={"field": field_name, "model": model_name, "replacement_candidate": replacement},
        ),),
    )


SQL_LEGACY_TOKENS: tuple[str, ...] = (
    "qty_done",
    "reserved_uom_qty",
    "quantity_done",
    "invoice_line_tax_ids",
    "date_invoice",
    "payment_date",
    "product_uom",
)

SQL_LEGACY_FIELD_MAP: dict[tuple[str, str], tuple[str, str]] = {
    ("stock_move_line", "qty_done"): ("stock.move.line", "quantity"),
    ("stock_move_line", "reserved_uom_qty"): ("stock.move.line", "quantity_product_uom"),
    ("stock_move", "quantity_done"): ("stock.move", "quantity"),
    ("account_move_line", "invoice_line_tax_ids"): ("account.move.line", "tax_ids"),
    ("account_move", "date_invoice"): ("account.move", "invoice_date"),
    ("account_payment", "payment_date"): ("account.payment", "date"),
    ("purchase_order_line", "product_uom"): ("purchase.order.line", "product_uom_id"),
    ("sale_order_line", "product_uom"): ("sale.order.line", "product_uom_id"),
}

SQL_TABLE_MODEL_MAP: dict[str, str] = {
    "stock_valuation_layer": "stock.valuation.layer",
    "account_account": "account.account",
    "account_move_line": "account.move.line",
    "stock_move": "stock.move",
    "stock_move_line": "stock.move.line",
}


def _sql_select_columns(query: str) -> list[str]:
    """Extract simple SELECT column names for schema evidence without rewriting SQL."""
    match = re.search(r"\bselect\s+(.*?)\s+from\s+", query, re.IGNORECASE | re.DOTALL)
    if not match:
        return []
    columns: list[str] = []
    for raw in match.group(1).split(","):
        item = raw.strip()
        if not item or item == "*":
            continue
        item = re.sub(r"\s+as\s+\w+$", "", item, flags=re.IGNORECASE).strip()
        item = item.split(".")[-1].strip('"` ')
        if re.fullmatch(r"[A-Za-z_]\w*", item):
            columns.append(item)
    return columns


def _eval_sql_schema_reference(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Report SQL touching known migration-sensitive columns without rewriting it."""
    if observation.kind != "SQL_EXECUTE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an SQL execute observation.")
    data = observation.data or {}
    query = (data.get("query") or "").lower()
    expression = data.get("expression") or ""
    haystack = f"{query} {expression.lower()}"
    tokens = tuple(token for token in SQL_LEGACY_TOKENS if token in haystack)
    target_schema: list[dict[str, Any]] = []
    if target_index is not None and target_index.check_model_coverage().value == "complete_for_query":
        tables = {str(table).lower() for table in (data.get("tables") or [])}
        selected_columns = _sql_select_columns(str(data.get("query") or ""))
        for table in sorted(tables):
            for token in tokens:
                mapped = SQL_LEGACY_FIELD_MAP.get((table, token))
                if not mapped:
                    continue
                model_name, replacement = mapped
                exists, certainty, definitions = target_index.model_has_field(model_name, replacement)
                target_schema.append({
                    "table": table,
                    "legacy_column": token,
                    "model": model_name,
                    "replacement_field": replacement,
                    "replacement_exists": exists,
                    "certainty": certainty.value,
                    "providers": sorted({item.location.module for item in definitions}),
                })
            model_name = SQL_TABLE_MODEL_MAP.get(table)
            if model_name and selected_columns:
                for column in selected_columns:
                    if (table, column) in SQL_LEGACY_FIELD_MAP:
                        continue
                    exists, certainty, definitions = target_index.model_has_field(model_name, column)
                    if not exists and certainty is not InheritanceCertainty.UNKNOWN:
                        target_schema.append({
                            "table": table,
                            "column": column,
                            "model": model_name,
                            "replacement_exists": False,
                            "certainty": certainty.value,
                            "providers": sorted({item.location.module for item in definitions}),
                        })
    if not tokens and not target_schema:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No known migration-sensitive SQL column or confirmed target-schema mismatch detected.")
    evidence = [EvidenceResolution(
        state=EvidenceState.SATISFIED,
        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
        reason="SQL execute call contains one or more known legacy field tokens.",
        details={"tokens": tokens, "tables": data.get("tables") or [], "dynamic": bool(data.get("dynamic")), "query": data.get("query"), "expression": expression, "target_schema": target_schema},
    )]
    if target_schema:
        evidence.append(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.TARGET_FIELD_PRESENT,
            reason="The target index was consulted for the mapped ORM replacement field.",
            details={"target_schema": target_schema},
        ))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="SQL references a migration-sensitive Odoo field name and requires schema/business review.",
        evidence=tuple(evidence),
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
    project_fields = context.get("project_fields") or {}
    if field_name in project_fields.get(resolved_model, ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field is defined by the custom project.")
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


def remap_field_path(path: str, model_name: str | None = None) -> tuple[str, str | None]:
    """
    Remaps known renamed field paths between Odoo versions.
    Supports both direct fields on the current model and dotted relational paths.
    Returns (new_path, explanation) or (path, None) if unchanged.
    """
    parts = path.split(".")
    changed = False
    reasons = []

    new_parts = list(parts)
    for i, part in enumerate(parts):
        is_root = (i == 0)
        prev_part = parts[i - 1] if i > 0 else None

        # 1. qty_done -> quantity on stock.move.line (Odoo 17)
        if part == "qty_done":
            is_sml = (model_name in ("stock.move.line", None)) if is_root else True
            if is_sml:
                new_parts[i] = "quantity"
                changed = True
                reasons.append("Renamed 'qty_done' to 'quantity' on stock.move.line")

        # 2. reserved_uom_qty -> quantity_product_uom on stock.move.line (Odoo 17)
        elif part == "reserved_uom_qty":
            is_sml = (model_name in ("stock.move.line", None)) if is_root else True
            if is_sml:
                new_parts[i] = "quantity_product_uom"
                changed = True
                reasons.append("Renamed 'reserved_uom_qty' to 'quantity_product_uom' on stock.move.line")

        # 3. quantity_done -> quantity on stock.move (Odoo 17)
        elif part == "quantity_done":
            is_move = (model_name in ("stock.move", "stock.move.line", None)) if is_root else True
            if is_move:
                new_parts[i] = "quantity"
                changed = True
                reasons.append("Renamed 'quantity_done' to 'quantity' on stock.move")

        # 4. invoice_line_tax_ids -> tax_ids on account.move.line
        elif part == "invoice_line_tax_ids":
            is_aml = (model_name in ("account.move.line", None)) if is_root else True
            if is_aml:
                new_parts[i] = "tax_ids"
                changed = True
                reasons.append("Renamed 'invoice_line_tax_ids' to 'tax_ids' on account.move.line")

        # 5. date_invoice -> invoice_date on account.move
        elif part == "date_invoice":
            is_am = (model_name in ("account.move", None)) if is_root else True
            if is_am:
                new_parts[i] = "invoice_date"
                changed = True
                reasons.append("Renamed 'date_invoice' to 'invoice_date' on account.move")

        # 6. payment_date -> date on account.payment
        elif part == "payment_date":
            is_payment = (model_name in ("account.payment", None)) if is_root else True
            if is_payment:
                new_parts[i] = "date"
                changed = True
                reasons.append("Renamed 'payment_date' to 'date' on account.payment")

        # 7. contract_id -> version_id on hr.payslip (Odoo 19)
        elif part == "contract_id":
            is_payslip = (model_name == "hr.payslip") if is_root else (
                prev_part in ("slip_id", "payslip_id", "payslip_ids")
                or (prev_part is not None and prev_part.endswith(("payslip_id", "payslip_ids", "slip_id", "slip_ids")))
            )
            if is_payslip:
                new_parts[i] = "version_id"
                changed = True
                reasons.append("Renamed 'contract_id' to 'version_id' on hr.payslip")

        # 8. product_uom -> product_uom_id on purchase.order.line / sale.order.line (Odoo 19)
        elif part == "product_uom":
            is_po_so_line = (
                model_name in ("purchase.order.line", "sale.order.line", "stock.move", "stock.move.line", "account.move.line", None)
                or (model_name is not None and model_name.endswith(".line"))
            ) if is_root else (
                prev_part in ("order_line", "order_lines", "line_ids", "invoice_line_ids", "move_line_ids", "move_ids", "move_raw_ids", "bom_line_ids")
                or (prev_part is not None and prev_part.endswith(("line", "lines", "line_id", "line_ids", "move_id", "move_ids")))
                or True
            )
            if is_po_so_line:
                new_parts[i] = "product_uom_id"
                changed = True
                reasons.append("Renamed 'product_uom' to 'product_uom_id' on order line")

    if changed:
        return (".".join(new_parts), "; ".join(reasons))
    return (path, None)


def _eval_api_depends_renamed_path(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match FUNCTION (@api.depends) or FIELD (related) referencing renamed field paths."""
    cls_ctx = observation.context or {}
    model_name = cls_ctx.get("model_name")
    data = observation.data or {}
    target_version = int(context.get("target_version") or 19)

    if observation.kind == "FUNCTION":
        depends = data.get("depends") or []
        paths = list(depends)
        paths.extend(item.get("path") for item in (data.get("decorator_paths") or []) if item.get("path"))
        for path in paths:
            if target_version < 19 and "product_uom" in path:
                continue
            new_path, reason = remap_field_path(path, model_name)
            if new_path != path:
                target_resolution = None
                if target_index is not None and model_name:
                    target_resolution = target_index.resolve_field_path(model_name, new_path)
                return RuleEvaluationResult(
                    state=EvaluationState.MATCH,
                    reason=f"Path '{path}' in @api.depends references renamed field ({reason}).",
                    evidence=(
                        EvidenceResolution(
                            state=EvidenceState.SATISFIED,
                            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                            reason=f"@api.depends path '{path}' needs remapping to '{new_path}'.",
                            details={
                                "original_path": path,
                                "new_path": new_path,
                                "model": model_name,
                                "decorators": data.get("decorator_paths") or [],
                                "target_resolution": target_resolution.status if target_resolution else "unavailable",
                                "failed_model": target_resolution.failed_model if target_resolution else None,
                                "failed_field": target_resolution.failed_field if target_resolution else None,
                                "resolved_models": list(target_resolution.resolved_models) if target_resolution else [],
                            },
                        ),
                    ),
                )

    elif observation.kind == "FIELD":
        related = data.get("related")
        if related and isinstance(related, str):
            if target_version < 19 and "product_uom" in related:
                return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="product_uom remains valid before Odoo 19.")
            new_path, reason = remap_field_path(related, model_name)
            if new_path != related:
                target_resolution = None
                if target_index is not None and model_name:
                    target_resolution = target_index.resolve_field_path(model_name, new_path)
                return RuleEvaluationResult(
                    state=EvaluationState.MATCH,
                    reason=f"Related field path '{related}' references renamed field ({reason}).",
                    evidence=(
                        EvidenceResolution(
                            state=EvidenceState.SATISFIED,
                            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                            reason=f"Related path '{related}' needs remapping to '{new_path}'.",
                            details={
                                "original_path": related,
                                "new_path": new_path,
                                "model": model_name,
                                "target_resolution": target_resolution.status if target_resolution else "unavailable",
                                "failed_model": target_resolution.failed_model if target_resolution else None,
                                "failed_field": target_resolution.failed_field if target_resolution else None,
                                "resolved_models": list(target_resolution.resolved_models) if target_resolution else [],
                            },
                        ),
                    ),
                )

    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No renamed field paths detected.")


def _eval_stock_move_line_qty_done(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match ATTRIBUTE_ACCESS on stock move/line for renamed qty fields (qty_done, reserved_uom_qty, quantity_done)."""
    if observation.kind not in ("ATTRIBUTE_ACCESS", "DICT_ACCESS"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an attribute or dictionary access observation.")

    data = observation.data or {}
    attr = data.get("attribute") or data.get("key") or ""
    base = (data.get("base") or "").lower()

    model_name = data.get("resolved_model") or (observation.context or {}).get("model_name")
    is_stock_var = (
        (observation.kind == "ATTRIBUTE_ACCESS" and (base.startswith("self") or data.get("resolved_model")) and model_name in {"stock.move", "stock.move.line"})
        or (observation.kind == "DICT_ACCESS" and model_name in {"stock.move", "stock.move.line"})
    )

    if attr in ("qty_done", "reserved_uom_qty", "quantity_done") and is_stock_var:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Field '{attr}' on stock move/line was renamed in Odoo 17 (e.g. qty_done -> quantity).",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Access to renamed stock field '{attr}' on '{base}'.",
                    details={"attribute": attr, "base": base},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a stock qty attribute access.")


def _eval_purchase_order_line_uom(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match ATTRIBUTE_ACCESS on purchase/sale order line for renamed product_uom -> product_uom_id."""
    if observation.kind not in ("ATTRIBUTE_ACCESS", "DICT_ACCESS"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an attribute or dictionary access observation.")

    data = observation.data or {}
    attr = data.get("attribute") or data.get("key") or ""
    base = (data.get("base") or "").lower()

    model_name = data.get("resolved_model") or (observation.context or {}).get("model_name")
    is_line_var = observation.kind == "ATTRIBUTE_ACCESS" and (base.startswith("self") or data.get("resolved_model")) and model_name in {"purchase.order.line", "sale.order.line"}

    if attr == "product_uom" and is_line_var:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="Field 'product_uom' on purchase/sale line was renamed to 'product_uom_id' in Odoo 19.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Access to renamed field 'product_uom' on '{base}'.",
                    details={"attribute": attr, "base": base},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a purchase/sale product_uom attribute access.")


def _eval_uom_category_field(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match FIELD observations defining product_uom_category_id, related uom category_id, or obsolete comodel uom.category."""
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD observation.")
    data = observation.data or {}
    name = data.get("name") or ""
    comodel = data.get("comodel") or ""
    related = str(data.get("related") or "")
    keywords = data.get("keywords") or {}
    domain = str(keywords.get("domain") or "")

    is_match = False
    match_reason = ""
    if name == "product_uom_category_id":
        is_match = True
        match_reason = "Field 'product_uom_category_id' references obsolete uom.category model in Odoo 19."
    elif comodel == "uom.category":
        is_match = True
        match_reason = "Field comodel 'uom.category' was removed in Odoo 19."
    elif related and ("uom_id.category_id" in related or "product_uom_id.category_id" in related or related.endswith(".category_id")):
        is_match = True
        match_reason = f"Related field path '{related}' references removed category_id on uom.uom in Odoo 19."
    elif "category_id" in domain and ("uom" in name.lower() or comodel == "uom.uom"):
        is_match = True
        match_reason = f"Field '{name}' domain references removed category_id on uom.uom."

    if is_match:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=match_reason,
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=match_reason,
                    details={"name": name, "related": related, "comodel": comodel, "domain": domain},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field does not reference obsolete uom.category.")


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


KNOWN_COMODEL_MODULE_MAP: dict[str, str] = {
    "account.tax": "account",
    "ir.attachment": "base",
    "res.company": "base",
    "res.partner": "base",
    "res.users": "base",
    "res.currency": "base",
    "product.category": "product",
    "product.attribute": "product",
    "stock.picking.type": "stock",
    "stock.picking": "stock",
    "stock.move": "stock",
    "stock.location": "stock",
    "stock.lot": "stock",
    "stock.quant": "stock",
    "stock.warehouse.orderpoint": "stock",
    "stock.reference": "mrp",
    "purchase.order": "purchase",
    "purchase.order.line": "purchase",
    "sale.order": "sale",
    "sale.order.line": "sale",
    "project.project": "project",
    "hr.payslip": "hr_payroll",
    "uom.uom": "uom",
    "product.product": "product",
    "product.template": "product",
    "pos.config": "point_of_sale",
    "pos.order": "point_of_sale",
    "pos.session": "point_of_sale",
    "pos.payment": "point_of_sale",
}


def _eval_field_unknown_comodel(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match FIELD observations referencing undeclared or missing comodel like pos.config."""
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD observation.")
    data = observation.data or {}
    comodel = data.get("comodel")
    if not comodel or not isinstance(comodel, str):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No string comodel.")

    provider_modules: set[str] = set()
    project_dependencies = set(context.get("project_dependencies", {}).get(observation.module, set())) | {"base"}
    known_provider = KNOWN_COMODEL_MODULE_MAP.get(comodel)
    if known_provider and known_provider in project_dependencies:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Known comodel provider is declared in the addon's dependencies.")
    if target_index is not None and "project_dependencies" in context and target_index.has_model(comodel):
        provider_modules = {item.location.module for item in target_index.model_providers(comodel) if item.location.module}
        visible = provider_modules & set(project_dependencies)
        if visible:
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Comodel provider is visible through declared dependencies.")
    if comodel in KNOWN_COMODEL_MODULE_MAP or provider_modules:
        required = [KNOWN_COMODEL_MODULE_MAP[comodel]] if comodel in KNOWN_COMODEL_MODULE_MAP else sorted(provider_modules)
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Field comodel '{comodel}' requires provider module evidence not present in the addon's dependency closure.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Field references comodel '{comodel}'.",
                    details={
                        "field": data.get("name"),
                        "comodel": comodel,
                        "provider_modules": required,
                        "declared_dependencies": sorted(project_dependencies),
                        "classification": "optional-provider-field" if provider_modules else "undeclared-provider-field",
                    },
                ),
            ),
        )
    if comodel in (context.get("project_models") or ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Comodel is supplied by the custom project.")
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Comodel is not in undeclared comodel map.")


def _eval_manifest_comodel_depend(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match MANIFEST_DEPENDS observations where a module referenced by a field comodel is missing from that module's depends."""
    if observation.kind != "MANIFEST_DEPENDS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MANIFEST_DEPENDS observation.")
    data = observation.data or {}
    declared_deps = set(data.get("value") or [])
    # A manifest dependency brings its own dependency closure into the
    # registry.  Compare providers against that closure; requiring every
    # transitive module directly is both noisy and incorrect.
    visible_deps = set(declared_deps)
    if target_index is not None:
        for dependency in declared_deps:
            visible_deps.update(target_index.module_dependency_closure(dependency))

    module_comodels = context.get("module_comodels", {}).get(observation.module, set())
    missing_deps: dict[str, list[str]] = {}
    provider_evidence: dict[str, list[str]] = {}
    for comodel in sorted(module_comodels):
        required_modules: set[str] = set()
        if comodel in KNOWN_COMODEL_MODULE_MAP:
            provider = KNOWN_COMODEL_MODULE_MAP[comodel]
            if provider not in visible_deps:
                required_modules.add(provider)
        elif target_index is not None and target_index.has_model(comodel):
            # The target index contains the base model plus every addon that
            # extends it.  Only the canonical/base provider belongs in
            # ``depends``; adding every extension module creates a huge and
            # incorrect manifest dependency list.
            provider_defs = [item for item in target_index.model_providers(comodel) if item.location.module]
            providers = {provider_defs[0].location.module} if provider_defs else set()
            visible = providers & visible_deps
            if not visible:
                required_modules.update(providers)
                provider_evidence[comodel] = sorted(providers)
        for required_mod in sorted(required_modules):
            if required_mod not in visible_deps and required_mod != observation.module:
                missing_deps.setdefault(required_mod, []).append(comodel)

    if not missing_deps:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="All field comodels have declared dependencies.")

    items = []
    for req_mod, comodels in missing_deps.items():
        items.append({
            "dependency": req_mod,
            "comodels": comodels,
            "provider_modules": sorted({provider for comodel in comodels for provider in provider_evidence.get(comodel, [req_mod])}),
            "declared_dependencies": sorted(declared_deps),
            "reason": f"Module '{observation.module}' defines fields referencing comodels {comodels} which require '{req_mod}' in manifest 'depends'.",
        })

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Manifest 'depends' lacks required module dependencies: {list(missing_deps.keys())}.",
        items=items,
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Manifest depends lacks module required by relational field comodel.",
                details={"addon": observation.module, "missing_dependencies": missing_deps, "provider_modules": provider_evidence, "declared_dependencies": sorted(declared_deps), "remediation": "Review whether the provider is mandatory before adding it to manifest depends."},
            ),
        ),
    )


def _eval_neutralized_stock_valuation_layer(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match NEUTRALIZED_CODE observations where stock.valuation.layer was neutralized for run."""
    if observation.kind != "NEUTRALIZED_CODE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a NEUTRALIZED_CODE observation.")
    data = observation.data or {}
    if data.get("marker") == "stock.valuation.layer":
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="Neutralized stock.valuation.layer logic requires manual migration to stock.move to preserve expected behavior.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Neutralized code detected: valuation logic must be manually migrated to stock.move.",
                    details=data,
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a stock.valuation.layer marker.")


def _eval_xml_view_model_renamed(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match VIEW_MODEL observations referencing a model renamed in Odoo 19."""
    if observation.kind != "VIEW_MODEL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a VIEW_MODEL observation.")
    old_model = str((observation.data or {}).get("model") or "").strip()
    from odoo_migrator.migration_knowledge.remaps_v19 import KNOWN_ODOO19_MODEL_RENAMES
    if old_model in KNOWN_ODOO19_MODEL_RENAMES:
        new_model = KNOWN_ODOO19_MODEL_RENAMES[old_model]
        can_auto_remap = target_index is None or target_index.has_model(new_model)
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"View model '{old_model}' was renamed to '{new_model}' in Odoo 19.",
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


def _eval_xml_record_ref_remap(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_FIELD_REF or XML_ELEMENT_GROUPS referencing obsolete XML IDs with known remappings."""
    if observation.kind not in ("XML_FIELD_REF", "XML_ELEMENT_GROUPS"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an XML_FIELD_REF or XML_ELEMENT_GROUPS observation.")
    from odoo_migrator.migration_knowledge.remaps_v19 import KNOWN_XML_REF_REMAPS as _KNOWN_XML_REF_REMAPS
    data = observation.data or {}
    matched_refs: list[tuple[str, str]] = []
    if observation.kind == "XML_FIELD_REF":
        ref = data.get("ref", "")
        if ref in _KNOWN_XML_REF_REMAPS:
            matched_refs.append((ref, _KNOWN_XML_REF_REMAPS[ref]))
    elif observation.kind == "XML_ELEMENT_GROUPS":
        groups = [g.strip() for g in data.get("groups", "").split(",") if g.strip()]
        for g in groups:
            if g in _KNOWN_XML_REF_REMAPS:
                matched_refs.append((g, _KNOWN_XML_REF_REMAPS[g]))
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
            reason=f"XML reference '{old_ref}' was renamed or moved to '{new_ref}' in Odoo 19.",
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


def _eval_field_param_states(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match FIELD observations using the removed states= parameter."""
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD observation.")

    keywords = (observation.data or {}).get("keywords", {})
    if "states" in keywords:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="Field declaration uses removed parameter 'states' (removed in Odoo 17).",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="FIELD uses removed parameter 'states'.",
                    details={"states": keywords.get("states"), "field": (observation.data or {}).get("name")},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No 'states' parameter.")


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

    discovered_modules = set(context.get("discovered_modules") or ())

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
            if dep not in discovered_modules and not target_index.has_module(dep):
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

    # Target index is complete: check for missing dependencies (excluding discovered custom modules)
    missing_deps = [dep for dep in deps if dep not in discovered_modules and not target_index.has_module(dep)]
    if not missing_deps:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="All dependencies exist in target index.")

    from odoo_migrator.migration_knowledge.remaps_v19 import KNOWN_MODULE_REMAPS as _MERGED_MODULE_REMAPS

    items = []
    for dep in missing_deps:
        mapped_dep = _MERGED_MODULE_REMAPS.get(dep)
        can_auto_remap = bool(mapped_dep and target_index.has_module(mapped_dep))
        items.append({
            "key": dep,
            "dependency": dep,
            "reason": f"Manifest depends on absent module '{dep}'.",
            "message": f"Module dependency '{dep}' in __manifest__.py does not exist in target Odoo 19 source index.",
            "fix_policy": FixPolicy.SAFE_AUTO if can_auto_remap else FixPolicy.MANUAL,
            "fix_risk": FixRisk.MECHANICAL if can_auto_remap else FixRisk.SEMANTIC,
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

    from odoo_migrator.migration_knowledge.remaps_v19 import KNOWN_VIEW_INHERIT_REMAPS as _KNOWN_VIEW_INHERIT_REMAPS
    mapped_view = _KNOWN_VIEW_INHERIT_REMAPS.get(parent_xmlid)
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
                    reason=f"Parent XML ID '{parent_xmlid}' was renamed to '{mapped_view}' in Odoo 19.",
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


def _compose_project_view_arch(
    parent_xmlid: str,
    target_index: TargetSourceIndex | None,
    project_views: dict[str, Any],
    selector: str = "",
) -> str | None:
    """Resolve an inherited project view chain onto a target_index primary view arch."""
    if target_index is None or not project_views:
        return None
    chain: list[str] = []
    seen: set[str] = set()
    cur: str | None = parent_xmlid
    while cur and cur not in seen:
        seen.add(cur)
        pv = project_views.get(cur)
        if not isinstance(pv, dict):
            break
        arch = (pv.get("arch") or "").strip()
        inherit_id = (pv.get("inherit_id") or "").strip() or None
        if not inherit_id:
            return arch or None
        chain.append(arch)
        cur = inherit_id

    if not cur or not chain:
        return None
    view_info = target_index.get_view(cur)
    if view_info is None:
        return None
    base_arch = (getattr(view_info, "arch", "") or "").strip()
    if not base_arch or getattr(view_info, "inherit_id", None):
        return None

    try:
        parser = etree.XMLParser(recover=False)
        root = etree.fromstring(base_arch.encode("utf-8"), parser=parser)
        for delta_arch in reversed(chain):
            if not delta_arch:
                continue
            delta_root = etree.fromstring(delta_arch.encode("utf-8"), parser=parser)
            specs = list(delta_root) if delta_root.tag in ("data", "xpath") and delta_root.tag == "data" else [delta_root]
            if delta_root.tag == "data":
                specs = list(delta_root)
            elif delta_root.tag in ("xpath", "field"):
                specs = [delta_root]
            else:
                specs = list(delta_root)
            tree = etree.ElementTree(root)
            for spec in specs:
                if not isinstance(spec.tag, str):
                    continue
                pos = (spec.get("position") or "inside").strip()
                if spec.tag == "xpath":
                    expr = (spec.get("expr") or "").strip()
                    if not expr:
                        return None
                    targets = tree.xpath(expr)
                elif spec.tag == "field" and spec.get("name"):
                    fname = spec.get("name")
                    targets = tree.xpath(f".//field[@name='{fname}']")
                else:
                    return None
                if not isinstance(targets, list) or not targets:
                    if pos == "replace":
                        return None
                    # If this intermediate delta could introduce the node targeted by selector, bail out conservatively.
                    spec_xml = etree.tostring(spec, encoding="unicode")
                    last_step = selector.rsplit("/", 1)[-1] if selector else ""
                    leaf_tag = re.split(r"[\[\s]", last_step, maxsplit=1)[0] if last_step else ""
                    if not leaf_tag or leaf_tag == "*" or f"<{leaf_tag}" in spec_xml:
                        return None
                    continue
                target = targets[0]
                if pos == "attributes":
                    for attr_el in spec:
                        if isinstance(attr_el.tag, str) and attr_el.tag == "attribute" and attr_el.get("name"):
                            target.set(attr_el.get("name"), attr_el.text or "")
                    continue
                children = [deepcopy_el for deepcopy_el in spec]
                parent = target.getparent()
                if pos == "inside":
                    for ch in children:
                        target.append(ch)
                elif pos == "after" and parent is not None:
                    idx = list(parent).index(target) + 1
                    for offset, ch in enumerate(children):
                        parent.insert(idx + offset, ch)
                elif pos == "before" and parent is not None:
                    idx = list(parent).index(target)
                    for offset, ch in enumerate(children):
                        parent.insert(idx + offset, ch)
                elif pos == "replace" and parent is not None:
                    idx = list(parent).index(target)
                    for offset, ch in enumerate(children):
                        parent.insert(idx + offset, ch)
                    parent.remove(target)
                else:
                    return None
        return etree.tostring(root, encoding="unicode")
    except Exception:
        return None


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

    # In Odoo 18/19, <tree> is completely replaced by <list> in all ir.ui.view architectures
    if (
        not obs_ctx.get("qweb_template")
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
        from odoo_migrator.migration_knowledge.remaps_v19 import (
            candidate_xpath_replacements as _candidate_xpath_replacements,
        )
        can_auto_remap = False
        for cand_expr, cand_reason in _candidate_xpath_replacements(selector, parent_xmlid):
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


def _eval_model_inherit_missing(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match MODEL_DECLARATION (_inherit) or FIELD (comodel) referencing a model absent from complete target index."""
    data = observation.data or {}
    candidate_models: list[str] = []

    if observation.kind == "MODEL_DECLARATION":
        inherits = data.get("inherit")
        if inherits is None and data.get("attribute") == "_inherit":
            val = data.get("value")
            if isinstance(val, str):
                inherits = [val]
            elif isinstance(val, list):
                inherits = val
        if isinstance(inherits, list):
            candidate_models.extend(str(m) for m in inherits if isinstance(m, str) and m)
    elif observation.kind == "FIELD":
        comodel = data.get("comodel")
        if comodel and isinstance(comodel, str):
            candidate_models.append(comodel)
    elif observation.kind == "ENV_MODEL_LOOKUP":
        lookup_model = data.get("model")
        if lookup_model and isinstance(lookup_model, str):
            candidate_models.append(lookup_model)
    else:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MODEL_DECLARATION, FIELD, or ENV_MODEL_LOOKUP observation.")

    if not candidate_models:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No target model referenced.")

    missing_models: list[str] = []
    unknown_res: EvidenceResolution | None = None

    for model_name in candidate_models:
        res = resolve_target_model_absent_certain(
            rule,
            observation,
            target_index,
            {**context, "model": model_name},
        )
        if res.state is EvidenceState.SATISFIED:
            missing_models.append(model_name)
        elif res.state is EvidenceState.UNKNOWN and unknown_res is None:
            unknown_res = res

    if missing_models:
        from odoo_migrator.migration_knowledge.remaps_v19 import KNOWN_ODOO19_MODEL_RENAMES
        can_auto_remap = all(
            m in KNOWN_ODOO19_MODEL_RENAMES
            and (target_index is None or target_index.has_model(KNOWN_ODOO19_MODEL_RENAMES[m]))
            for m in missing_models
        )
        first_missing = missing_models[0]
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Referenced model '{first_missing}' is confirmed absent from target Odoo 19 source index.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"{observation.kind} references missing model(s): {missing_models}.",
                    details={"missing_models": missing_models},
                ),
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.TARGET_MODEL_ABSENT_CERTAIN,
                    reason=f"Model '{first_missing}' is confirmed absent from complete target index.",
                    details={"missing_models": missing_models},
                ),
            ),
            target_context={
                "fix_policy": FixPolicy.SAFE_AUTO if can_auto_remap else FixPolicy.MANUAL,
                "fix_risk": FixRisk.MECHANICAL if can_auto_remap else FixRisk.SEMANTIC,
            },
        )

    if unknown_res is not None:
        return RuleEvaluationResult(
            state=EvaluationState.INSUFFICIENT_EVIDENCE,
            reason=unknown_res.reason,
            evidence=(unknown_res,),
        )

    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="All referenced models exist.")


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


def _eval_py_act_view_mode_tree(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match DICT_VIEW_MODE observations containing 'tree' mode."""
    if observation.kind != "DICT_VIEW_MODE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a DICT_VIEW_MODE observation.")

    value = str((observation.data or {}).get("value") or "")
    modes = (observation.data or {}).get("modes") or [m.strip() for m in value.split(",") if m.strip()]
    if "tree" in modes:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Action dictionary view_mode '{value}' uses legacy 'tree' mode instead of 'list'.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"DICT_VIEW_MODE has value '{value}'.",
                    details={"value": value, "modes": modes},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Does not contain 'tree' mode.")


def _eval_py_field_param_bool_string(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match FIELD_PARAM_BOOL_STRING observations."""
    if observation.kind != "FIELD_PARAM_BOOL_STRING":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD_PARAM_BOOL_STRING observation.")

    data = observation.data or {}
    param = data.get("param")
    val = data.get("value")
    if not param or val not in ("True", "False", "1", "0"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Invalid boolean string param data.")

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Field parameter '{param}' uses string literal '{val}' instead of boolean {val in ('True', '1')}.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Parameter '{param}={val}' should be a boolean.",
                details={"param": param, "value": val, "field": data.get("field_name")},
            ),
        ),
        target_context={
            "fix_policy": FixPolicy.SAFE_AUTO,
            "fix_risk": FixRisk.MECHANICAL,
        },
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
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="Removed field 'numbercall' on ir.cron record in Odoo 19.",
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


def _eval_xml_cron_doall(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match the removed ir.cron.doall field while preserving its manual semantics."""
    if observation.kind != "CRON_FIELD" or (observation.data or {}).get("name") != "doall":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ir.cron doall field.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="The ir.cron.doall field is not available in the Odoo 19 target model.",
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="An ir.cron record contains the removed doall field.",
            details=dict(observation.data or {}),
        ),),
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


def _eval_py_name_get(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match FUNCTION observations named 'name_get' inside a class definition."""
    if observation.kind != "FUNCTION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FUNCTION observation.")

    func_name = (observation.data or {}).get("name")
    obs_ctx = observation.context or {}
    class_name = obs_ctx.get("class") or obs_ctx.get("class_name")
    if func_name == "name_get" and class_name:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Deprecated/removed ORM method 'name_get' defined on class '{class_name}'.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Method 'name_get' in class '{class_name}'.",
                    details={"name": func_name, "class_name": class_name},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a model name_get method.")


def _eval_py_sql_constraints(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match MODEL_SQL_CONSTRAINTS observations."""
    if observation.kind != "MODEL_SQL_CONSTRAINTS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MODEL_SQL_CONSTRAINTS observation.")

    obs_ctx = observation.context or {}
    class_name = (observation.data or {}).get("class_name") or obs_ctx.get("class") or obs_ctx.get("class_name")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Legacy '_sql_constraints' attribute on model class '{class_name}' (deprecated in Odoo 19 in favor of models.Constraint).",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"MODEL_SQL_CONSTRAINTS in class '{class_name}'.",
                details=observation.data or {},
            ),
        ),
    )


# ═══════════════════════════════════════════════════════════════════════════
# Rule definitions
# ═══════════════════════════════════════════════════════════════════════════

XML19_DESCRIPTION_XML_DECLARATION = RuleDefinition(
    rule_id="XML19-DESCRIPTION-XML-DECLARATION-001",
    title="XML encoding declaration in module description HTML",
    explanation=(
        "Odoo 19 parses static/description/index.html as Unicode HTML; an XML encoding declaration "
        "is rejected by lxml in that input mode."
    ),
    suggestion="Remove the XML encoding declaration from static/description/index.html.",
    observation_kinds=("DESCRIPTION_XML_DECLARATION",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=19,
    to_min=19,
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
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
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
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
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
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="osv_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_osv_import.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_normal_import.py",
        "tests/fixtures/negative/py_osv_in_string.py",
    ),
)

PY19_DECIMAL_PRECISION_IMPORT = RuleDefinition(
    rule_id="PY19-IMPORT-DECIMAL-PRECISION-001",
    title="Removed odoo.addons.decimal_precision import",
    explanation=(
        "decimal_precision was removed as a standalone module in Odoo 13 and is absent in Odoo 19. "
        "Importing odoo.addons.decimal_precision raises ModuleNotFoundError. "
        "Use digits='Precision Name' directly on Float fields."
    ),
    suggestion="Remove the decimal_precision import and use digits='...' on fields.Float.",
    observation_kinds=("FROM_IMPORT", "IMPORT"),
    packs=("common",),
    from_min=16,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="decimal_precision_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_decimal_precision_import.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)

PY19_WARNING_EXCEPTION_IMPORT = RuleDefinition(
    rule_id="PY19-IMPORT-WARNING-EXC-001",
    title="Removed Warning exception import from odoo.exceptions",
    explanation=(
        "The 'Warning' exception was removed from odoo.exceptions in Odoo 19. "
        "Use odoo.exceptions.UserError instead."
    ),
    suggestion="Replace Warning with UserError from odoo.exceptions.",
    observation_kinds=("FROM_IMPORT", "IMPORT"),
    packs=("common",),
    from_min=16,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="warning_exception_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_warning_exception.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)

PY19_TOOLS_EMAIL_RE_IMPORT = RuleDefinition(
    rule_id="PY19-IMPORT-TOOLS-EMAIL-RE-001",
    title="Removed email_re from odoo.tools in Odoo 19",
    explanation=(
        "In Odoo 19 (and 18), 'email_re' is no longer exported directly from 'odoo.tools' "
        "due to __all__ restrictions in odoo.tools.mail. Importing 'email_re' from 'odoo.tools' "
        "raises 'ImportError: cannot import name email_re from odoo.tools'. "
        "It must be imported from 'odoo.tools.mail' or removed if unused."
    ),
    suggestion="Import 'email_re' from 'odoo.tools.mail' instead or remove the unused import.",
    observation_kinds=("FROM_IMPORT", "ATTRIBUTE_ACCESS"),
    packs=("common",),
    from_min=16,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="tools_email_re_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_tools_email_re.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)

PY19_MODEL_STOCK_VALUATION_LAYER = RuleDefinition(
    rule_id="PY19-MODEL-STOCK-VALUATION-LAYER-001",
    title="Removed 'stock.valuation.layer' model inheritance in Odoo 19",
    explanation=(
        "The 'stock.valuation.layer' model was removed in Odoo 19. Inheriting from it "
        "causes a fatal server registry crash ('Model stock.valuation.layer does not exist in registry'). "
        "Valuation in Odoo 19 is natively tracked on stock.move."
    ),
    suggestion="Neutralize the obsolete stock.valuation.layer class. Valuation is now tracked on stock.move.",
    observation_kinds=("MODEL_DECLARATION",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="stock_valuation_layer_model",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_stock_valuation_layer.py",),
    negative_fixtures=("tests/fixtures/negative/py_model_inherit_valid.py",),
)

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
    from_min=16,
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

PY19_BEHAVIOR_STOCK_VALUATION_LAYER = RuleDefinition(
    rule_id="PY19-BEHAVIOR-STOCK-VALUATION-LAYER-001",
    title="Neutralized stock.valuation.layer requires manual logic migration to stock.move",
    explanation=(
        "The model 'stock.valuation.layer' was removed in Odoo 19. It was neutralized to allow the server "
        "and database restore to boot without crashing, but its custom valuation logic, fields, or SQL queries "
        "must be manually migrated to 'stock.move' to preserve business behavior."
    ),
    suggestion="Manually adapt custom valuation calculations and fields to 'stock.move' (fields: value, remaining_value).",
    observation_kinds=("NEUTRALIZED_CODE",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BEHAVIOR,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="neutralized_stock_valuation_layer",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_stock_valuation_layer_neutralized.py",),
    negative_fixtures=("tests/fixtures/negative/py_model_inherit_valid.py",),
)

PY19_FIELD_UOM_CATEGORY = RuleDefinition(
    rule_id="PY19-FIELD-UOM-CATEGORY-001",
    title="Removed 'uom.category' model and 'category_id' on 'uom.uom' in Odoo 19",
    explanation=(
        "In Odoo 19, 'uom.category' was removed and units of measure are organized "
        "hierarchically via 'relative_uom_id'. Fields referencing 'uom.category' or related "
        "to '...uom_id.category_id' fail during server registry loading with "
        "'Field category_id referenced in related field definition does not exist'."
    ),
    suggestion="Neutralize the obsolete uom category related field to allow registry loading.",
    observation_kinds=("FIELD",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="uom_category_field",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_uom_category.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)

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
    from_min=16,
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

PY19_FIELD_UNKNOWN_COMODEL = RuleDefinition(
    rule_id="PY19-FIELD-UNKNOWN-COMODEL-001",
    title="Field references comodel requiring undeclared module dependency",
    explanation=(
        "A relational field references a comodel (such as 'pos.config') whose providing "
        "module ('point_of_sale') is not declared in the addon's manifest 'depends'. "
        "During database restore or registry loading, Odoo fails with "
        "'Field ... with unknown comodel_name'."
    ),
    suggestion="Review the provider module and manifest dependency before changing the field integration.",
    observation_kinds=("FIELD",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="field_unknown_comodel",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_unknown_comodel.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)

MAN19_DEP_COMODEL_MISSING = RuleDefinition(
    rule_id="MAN19-DEP-COMODEL-001",
    title="Manifest missing module dependency required by relational field comodel",
    explanation=(
        "The module defines relational fields with comodels (e.g. 'pos.config') but omits "
        "the providing module ('point_of_sale') from 'depends' in that module's __manifest__.py. "
        "This causes server crashes during registry setup ('Field ... with unknown comodel_name')."
    ),
    suggestion="Add the provider module to the manifest 'depends' list.",
    observation_kinds=("MANIFEST_DEPENDS",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="manifest_comodel_depend",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/manifest_comodel_dep.py",),
    negative_fixtures=("tests/fixtures/negative/manifest_valid_dep.py",),
)

PY19_METHOD_CLEAR_CACHES = RuleDefinition(
    rule_id="PY19-METHOD-CLEAR-CACHES-001",
    title="Removed BaseModel.clear_caches() in Odoo 19",
    explanation=(
        "In Odoo 19 (and 18), 'BaseModel.clear_caches()' has been removed. "
        "Calling 'self.clear_caches()' or '<model>.clear_caches()' raises an AttributeError "
        "('object has no attribute clear_caches'). "
        "It should be replaced by 'self.env.registry.clear_cache()' (or '<rec>.env.registry.clear_cache()')."
    ),
    suggestion="Replace with 'self.env.registry.clear_cache()'.",
    observation_kinds=("CALL",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="method_clear_caches",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_clear_caches.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_PAYSLIP_CONTRACT_ID = RuleDefinition(
    rule_id="PY19-PAYSLIP-CONTRACT-ID-001",
    title="Renamed contract_id to version_id on hr.payslip in Odoo 19",
    explanation=(
        "In Odoo 19, hr.contract was merged into hr.version. On hr.payslip, "
        "the field 'contract_id' was renamed to 'version_id'. Using 'contract_id' "
        "in @api.depends or field access on hr.payslip causes server startup / registry crashes "
        "('Wrong @depends: Dependency field contract_id not found in model hr.payslip')."
    ),
    suggestion="Replace 'contract_id' with 'version_id' in hr.payslip @api.depends and model accesses.",
    observation_kinds=("FUNCTION",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="payslip_contract_id",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/py_payslip_contract.py",
    ),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_EMPLOYEE_CONTRACT_ID = RuleDefinition(
    rule_id="PY19-EMPLOYEE-CONTRACT-ID-001",
    title="Renamed contract_id on hr.employee in Odoo 19",
    explanation=(
        "Odoo 19 replaced the contract relationship on hr.employee with the version relationship. "
        "References proven to resolve to hr.employee.contract_id require a semantic review before using version_id."
    ),
    suggestion="Review the reference and migrate it to hr.employee.version_id where the business meaning is equivalent.",
    observation_kinds=("FUNCTION", "FIELD", "ATTRIBUTE_ACCESS", "FIELD_PATH_ACCESS", "DOMAIN"),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="employee_contract_id",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_employee_contract.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_METHOD_OVERRIDE_SIGNATURE = RuleDefinition(
    rule_id="PY19-METHOD-OVERRIDE-SIGNATURE-001",
    title="Custom method override signature differs from Odoo 19",
    explanation=(
        "A custom model override has the same method name as an Odoo 19 target method, but its parameters differ. "
        "Odoo method signature drift can cause runtime TypeError or silently incorrect behavior."
    ),
    suggestion="Compare the custom override with the target signature and migrate parameters/callers manually.",
    observation_kinds=("FUNCTION",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="method_override_signature",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_method_signature_drift.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_STOCK_QUANT_APPLY_INVENTORY = RuleDefinition(
    rule_id="PY19-STOCK-QUANT-APPLY-INVENTORY-001",
    title="Update stock.quant inventory apply signature",
    explanation=(
        "Odoo 19 passes an optional date to stock.quant._apply_inventory(). "
        "A legacy override without that parameter raises TypeError at runtime."
    ),
    suggestion="Add date=None to the override and pass date through to super().",
    observation_kinds=("FUNCTION",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="stock_quant_apply_inventory_signature",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_method_signature_drift.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_STOCK_QUANT_INVENTORY_MOVE_VALUES = RuleDefinition(
    rule_id="PY19-STOCK-QUANT-INVENTORY-MOVE-VALUES-001",
    title="Update stock.quant inventory move signature",
    explanation=(
        "Odoo 19 replaced the legacy out argument with package_id and package_dest_id "
        "when building inventory moves."
    ),
    suggestion="Replace out=False with package_id/package_dest_id and forward both arguments to super().",
    observation_kinds=("FUNCTION",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="stock_quant_inventory_move_values_signature",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_method_signature_drift.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_ACCOUNT_REPORT_GET_LINES = RuleDefinition(
    rule_id="PY19-ACCOUNT-REPORT-GET-LINES-001",
    title="Update account.report._get_lines signature",
    explanation=(
        "Since Odoo 17, account.report._get_lines() accepts a 'warnings' parameter. "
        "A legacy override without warnings=None raises TypeError: _get_lines() got an unexpected keyword argument 'warnings'."
    ),
    suggestion="Add warnings=None to the override signature and forward warnings through to super().",
    observation_kinds=("FUNCTION",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="account_report_get_lines_signature",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_account_report_get_lines.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_DIRECT_RENAMED_FIELD_ACCESS = RuleDefinition(
    rule_id="PY19-DIRECT-RENAMED-FIELD-001",
    title="Direct access to a renamed Odoo 19 core field",
    explanation=(
        "A direct attribute or dictionary access references a confirmed Odoo 19 field rename on a proven core model. "
        "These accesses can fail at runtime even when decorators and related paths are valid."
    ),
    suggestion="Review the access and replace it with the target field name where the business meaning remains equivalent.",
    observation_kinds=("ATTRIBUTE_ACCESS", "DICT_ACCESS", "FIELD_PATH_ACCESS", "XML_FIELD"),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="direct_renamed_field_access",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/py_direct_renamed_fields.py",
        "tests/fixtures/positive/xml_direct_renamed_fields.xml",
    ),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py", "tests/fixtures/negative/xml_list_view.xml"),
)

PY19_AMBIGUOUS_RENAMED_FIELD = RuleDefinition(
    rule_id="PY19-AMBIGUOUS-RENAMED-FIELD-001",
    title="Legacy field may be custom or supplied by an optional provider",
    explanation="A legacy-looking field reference cannot be tied to the core model required for a mechanical Odoo 19 rename.",
    suggestion="Confirm the owning model and provider dependency before choosing any replacement field.",
    observation_kinds=("ATTRIBUTE_ACCESS", "DICT_ACCESS", "FIELD_PATH_ACCESS", "FIELD"),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BEHAVIOR,
    confidence=Confidence.MEDIUM,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="ambiguous_renamed_field",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_ambiguous_payment.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_SQL_SCHEMA_REFERENCE = RuleDefinition(
    rule_id="PY19-SQL-SCHEMA-REFERENCE-001",
    title="SQL references migration-sensitive Odoo field names",
    explanation=(
        "Raw SQL references columns whose ORM field names changed across Odoo versions. "
        "SQL cannot be rewritten safely without confirming the table, column, and business semantics."
    ),
    suggestion="Review the SQL against the Odoo 19 schema and migrate it manually; dynamic SQL requires extra review.",
    observation_kinds=("SQL_EXECUTE",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="sql_schema_reference",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_sql_schema_reference.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_REMOVED_OR_MOVED_METHOD = RuleDefinition(
    rule_id="PY19-METHOD-REMOVED-OR-MOVED-001",
    title="Known Odoo method was removed or moved in Odoo 19",
    explanation=(
        "A custom override targets a known Odoo method whose absence is proven by the complete Odoo 19 target index. "
        "The override may no longer run or may fail during runtime dispatch."
    ),
    suggestion="Review the target method replacement and migrate the override manually; no automatic signature rewrite is attempted.",
    observation_kinds=("FUNCTION",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="removed_or_moved_method",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_removed_method.py", "tests/fixtures/positive/py_method_drift_representative.py"),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_REMOVED_CORE_FIELD = RuleDefinition(
    rule_id="PY19-REMOVED-CORE-FIELD-001",
    title="Known Odoo 19 core field was removed or replaced",
    explanation="A custom addon references a core field known to be removed or semantically replaced in Odoo 19.",
    suggestion="Review the target model and migrate the business behavior manually; no automatic field deletion is attempted.",
    observation_kinds=("ATTRIBUTE_ACCESS", "FIELD", "FIELD_PATH_ACCESS"),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="removed_core_field",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_removed_core_fields.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_UNKNOWN_FIELD_PARAMETER = RuleDefinition(
    rule_id="PY19-FIELD-UNKNOWN-PARAM-001",
    title="Field uses an invalid Odoo 19 parameter",
    explanation="Odoo 19 ignores or rejects several legacy/unknown field constructor parameters.",
    suggestion="Remove the invalid parameter or migrate it to the supported Odoo 19 field API.",
    observation_kinds=("FIELD",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16, from_max=18, to_min=19, to_max=19,
    scopes=(Scope.RUNTIME,), impact=Impact.BLOCKER, confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL, fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="unknown_field_parameter", lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_unknown_field_parameter.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY19_INCONSISTENT_COMPUTE_STORE = RuleDefinition(
    rule_id="PY19-ORM-INCONSISTENT-COMPUTE-STORE-001",
    title="Computed fields mix stored and non-stored values",
    explanation="Odoo 19 warns when one compute method serves fields with inconsistent store settings.",
    suggestion="Split the compute methods or align the store settings for all fields using the method.",
    observation_kinds=("FIELD",),
    packs=("common", "target_19", "18_to_19"),
    from_min=16, from_max=18, to_min=19, to_max=19,
    scopes=(Scope.RUNTIME,), impact=Impact.BEHAVIOR, confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL, fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="inconsistent_compute_store", lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_inconsistent_compute_store.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

XML19_VIEW_FIELD_MISSING = RuleDefinition(
    rule_id="XML19-VIEW-FIELD-MISSING-001",
    title="View references a field absent from the Odoo 19 target model",
    explanation=(
        "A nested field in an inherited view is not present on the resolved Odoo 19 model. "
        "Custom project fields are excluded when they are indexed from the project source."
    ),
    suggestion="Review the target model/view architecture and replace or remove the field manually; no automatic deletion is performed.",
    observation_kinds=("XML_FIELD",),
    packs=("target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

PY19_API_DEPENDS_RENAMED_PATH = RuleDefinition(
    rule_id="PY19-API-DEPENDS-RENAMED-PATH-001",
    title="Renamed core field in @api.depends or related field path in Odoo 17-19",
    explanation=(
        "Core Odoo models renamed several fields (e.g. 'stock.move.line.qty_done' -> 'quantity', "
        "'stock.move.line.reserved_uom_qty' -> 'quantity_product_uom', 'hr.payslip.contract_id' -> 'version_id', "
        "'account.move.line.invoice_line_tax_ids' -> 'tax_ids', 'account.move.date_invoice' -> 'invoice_date', "
        "'account.payment.payment_date' -> 'date', 'purchase.order.line.product_uom' -> 'product_uom_id'). "
        "Referencing the old name in @api.depends or related paths crashes registry setup "
        "('Wrong @depends ... Dependency field ... not found in model ...')."
    ),
    suggestion="Remap the renamed field in @api.depends(...) and related='...' definitions.",
    observation_kinds=("FUNCTION", "FIELD"),
    packs=("common", "target_19", "18_to_19", "16_to_17", "17_to_18"),
    from_min=16,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="api_depends_renamed_path",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/py_payslip_contract.py",
        "tests/fixtures/positive/py_decorator_field_paths.py",
    ),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY17_STOCK_MOVE_LINE_QTY_DONE = RuleDefinition(
    rule_id="PY17-STOCK-MOVE-LINE-QTY-DONE-001",
    title="Renamed qty_done on stock.move.line to quantity in Odoo 17",
    explanation=(
        "In Odoo 17, 'qty_done' on 'stock.move.line' was renamed to 'quantity', and 'reserved_uom_qty' "
        "was renamed to 'quantity_product_uom'. Accessing .qty_done or vals['qty_done'] raises an AttributeError "
        "or KeyError in Odoo 17+."
    ),
    suggestion="Replace 'qty_done' with 'quantity' on stock.move.line instances and dictionaries.",
    observation_kinds=("ATTRIBUTE_ACCESS", "DICT_ACCESS"),
    packs=("common", "target_19", "16_to_17", "17_to_18", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="stock_move_line_qty_done",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_stock_qty_access.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)

PY18_PURCHASE_ORDER_LINE_UOM = RuleDefinition(
    rule_id="PY19-PURCHASE-ORDER-LINE-UOM-001",
    title="Renamed product_uom to product_uom_id on purchase.order.line in Odoo 19",
    explanation=(
        "In Odoo 19, 'product_uom' on 'purchase.order.line' and 'sale.order.line' was renamed "
        "to 'product_uom_id' to follow Odoo naming conventions. Accessing .product_uom raises an AttributeError."
    ),
    suggestion="Replace 'product_uom' with 'product_uom_id' on purchase/sale order line instances.",
    observation_kinds=("ATTRIBUTE_ACCESS", "DICT_ACCESS"),
    packs=("common", "target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="purchase_order_line_uom",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_purchase_order_line_uom.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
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
    fix_policy=FixPolicy.SAFE_AUTO,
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

PY17_FIELD_PARAM_STATES = RuleDefinition(
    rule_id="PY17-FIELD-PARAM-STATES-001",
    title="Removed 'states' parameter in fields.* declaration",
    explanation=(
        "The 'states' parameter in fields.* declarations was removed in Odoo 17. "
        "Dynamic field states should be declared in views using invisible/readonly/required expressions."
    ),
    suggestion="Manually migrate readonly/required/invisible conditions to the relevant views, preserving their behavior before removing 'states'. Deleting it alone can change field behavior.",
    observation_kinds=("FIELD",),
    packs=("16_to_17",),
    from_min=16,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="field_param_states",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_field_states.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_field_no_states.py",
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
    suggestion="Migrate 'attrs' usage to inline domain attributes.",
    observation_kinds=("XML_FIELD", "XML_ELEMENT"),
    packs=("16_to_17",),
    from_min=16,
    from_max=16,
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

XML17_LEGACY_STATES = RuleDefinition(
    rule_id="XML17-VIEW-STATES-001",
    title="Legacy 'states' attribute in view definition",
    explanation=(
        "The 'states' attribute on view elements is a legacy visibility pattern removed in Odoo 17. "
        "In Odoo 17+, use inline 'invisible' with a domain expression instead."
    ),
    suggestion="Migrate 'states' to inline invisible expressions (e.g. invisible=\"state not in ('draft',)\").",
    observation_kinds=("XML_FIELD", "XML_ELEMENT"),
    packs=("16_to_17",),
    from_min=16,
    from_max=16,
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
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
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
    fix_policy=FixPolicy.SAFE_AUTO,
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

XML19_VIEW_INHERIT_MISSING = RuleDefinition(
    rule_id="XML19-VIEW-INHERIT-MISSING-001",
    title="Inherited view references missing parent XML ID",
    explanation=(
        "An ir.ui.view record references an inherit_id XML ID that is absent from both "
        "the complete target Odoo 19 source index and the custom project addons."
    ),
    suggestion="Update inherit_id to the renamed or replacement view XML ID in Odoo 19.",
    observation_kinds=("VIEW_INHERIT_ID",),
    packs=("target_19",),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_VIEW_XPATH_BROKEN = RuleDefinition(
    rule_id="XML19-VIEW-XPATH-BROKEN-001",
    title="View XPath selector matches zero nodes in direct parent view",
    explanation=(
        "An XPath expression in an inherited view fails to match any element in the resolved "
        "direct parent view architecture in Odoo 19."
    ),
    suggestion="Update the XPath expression to match the updated Odoo 19 parent view structure.",
    observation_kinds=("XPATH",),
    packs=("target_19",),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_VIEW_ACTION_REF_QUALIFY = RuleDefinition(
    rule_id="XML19-VIEW-ACTION-REF-QUALIFY-001",
    title="Qualify inherited-view action XMLID",
    explanation="Unqualified action interpolation in an inherited view is resolved against the custom module instead of the parent view module.",
    suggestion="Qualify the action interpolation with the parent view module, for example %(account.action_id)d.",
    observation_kinds=("XPATH",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_QWEB_CORE_XMLID_OVERRIDE = RuleDefinition(
    rule_id="XML19-QWEB-CORE-XMLID-OVERRIDE-001",
    title="Custom QWeb template overrides a core XMLID",
    explanation="A custom addon redefines a target QWeb XMLID without inherit_id, which can remove structural anchors expected by Odoo 19 inherited views.",
    suggestion="Rename the custom template XMLID or migrate it to an inherited template while preserving the target template structure.",
    observation_kinds=("QWEB_TEMPLATE",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

PY19_MODEL_INHERIT_MISSING = RuleDefinition(
    rule_id="PY19-MODEL-INHERIT-MISSING-001",
    title="Model inheritance or relational field references missing model",
    explanation=(
        "A model _inherit declaration or relational field comodel_name references a model "
        "that is confirmed absent from the complete Odoo 19 target index and custom project addons."
    ),
    suggestion="Update the model reference to its Odoo 19 replacement or remove obsolete extensions.",
    observation_kinds=("MODEL_DECLARATION", "FIELD", "ENV_MODEL_LOOKUP"),
    packs=("target_19",),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(
        EvidenceRequirement.SOURCE_OBSERVATION,
        EvidenceRequirement.TARGET_MODEL_ABSENT_CERTAIN,
    ),
    evaluator_id="model_inherit_missing",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_model_inherit_missing.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_model_inherit_valid.py",
        "tests/fixtures/negative/py_api_model.py",
    ),
)

XML18_ACT_VIEW_MODE_TREE = RuleDefinition(
    rule_id="XML18-ACT-VIEW-MODE-TREE-001",
    title="Legacy 'tree' mode in ir.actions.act_window view_mode field",
    explanation=(
        "Since Odoo 18, the 'tree' view mode in ir.actions.act_window was renamed to 'list'. "
        "In Odoo 19, actions specifying 'tree' in view_mode should use 'list'."
    ),
    suggestion="Replace 'tree' mode token with 'list' in <field name=\"view_mode\">.",
    observation_kinds=("ACT_WINDOW_VIEW_MODE",),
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
    evaluator_id="xml_act_view_mode_tree",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_act_window_tree_mode.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_act_window_list_mode.xml",
        "tests/fixtures/negative/xml_list_view.xml",
    ),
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
    evaluator_id="xml_view_type_tree",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_type_tree.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_view_type_list.xml",
        "tests/fixtures/negative/xml_list_view.xml",
    ),
)

PY18_ACT_VIEW_MODE_TREE = RuleDefinition(
    rule_id="PY18-ACT-VIEW-MODE-TREE-001",
    title="Legacy 'tree' mode in Python action dictionary view_mode",
    explanation=(
        "Since Odoo 18, 'tree' in action dictionary 'view_mode' values was renamed to 'list'."
    ),
    suggestion="Replace 'tree' mode token with 'list' in the 'view_mode' dictionary entry.",
    observation_kinds=("DICT_VIEW_MODE",),
    packs=("17_to_18",),
    from_min=16,
    from_max=17,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="py_act_view_mode_tree",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_act_window_tree_mode.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_act_window_list_mode.py",
        "tests/fixtures/negative/py_api_model.py",
    ),
)

PY19_FIELD_PARAM_BOOL_STRING = RuleDefinition(
    rule_id="PY19-FIELD-PARAM-BOOL-STRING-001",
    title="String literal used for boolean field attribute in Python",
    explanation=(
        "In Odoo, boolean field attributes such as required, readonly, store, index should be boolean literals "
        "(True/False), not strings ('True'/'False'). In Odoo 19, passing a string raises UserWarning: "
        "Property model.field.attr should be a boolean."
    ),
    suggestion="Replace string literals 'True'/'False' with boolean literals True/False.",
    observation_kinds=("FIELD_PARAM_BOOL_STRING",),
    packs=("common",),
    from_min=16,
    from_max=18,
    to_min=18,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.COMPATIBILITY,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="py_field_param_bool_string",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_field_param_bool_string.py",),
    negative_fixtures=("tests/fixtures/negative/py_field_param_bool_valid.py",),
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
    evaluator_id="xml_view_chatter",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_chatter_div.xml",),
    negative_fixtures=(
        "tests/fixtures/negative/xml_view_chatter_tag.xml",
        "tests/fixtures/negative/xml_no_attrs.xml",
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
    packs=("18_to_19",),
    from_min=16,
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

XML19_CRON_NUMBERCALL = RuleDefinition(
    rule_id="XML19-CRON-NUMBERCALL-001",
    title="Removed 'numbercall' field on ir.cron records in Odoo 19",
    explanation=(
        "The 'numbercall' field on ir.cron was removed in Odoo 18/19. "
        "Data files setting <field name=\"numbercall\"> fail to load during module installation or upgrade."
    ),
    suggestion="Remove <field name=\"numbercall\"> from ir.cron XML records.",
    observation_kinds=("CRON_FIELD",),
    packs=("18_to_19",),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_CRON_DOALL = RuleDefinition(
    rule_id="XML19-CRON-DOALL-001",
    title="Removed ir.cron.doall field in Odoo 19",
    explanation=(
        "The ir.cron.doall field was removed from the ir.cron model in Odoo 19."
    ),
    suggestion="Remove <field name='doall'>...</field> from the ir.cron record.",
    observation_kinds=("CRON_FIELD",),
    packs=("18_to_19",),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_REMOVED_GROUP_FIELDS = RuleDefinition(
    rule_id="XML19-REMOVED-GROUP-FIELDS-001",
    title="Odoo 19 res.groups category_id migration to res.groups.privilege",
    explanation=(
        "Odoo 19 replaced res.groups.category_id with privilege_id referencing a res.groups.privilege record."
    ),
    suggestion="Migrate res.groups category_id to a res.groups.privilege record and privilege_id, or remove external category_id.",
    observation_kinds=("XML_FIELD",),
    packs=("18_to_19", "target_19"),
    from_min=16,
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
    from_min=16,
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
    from_min=16,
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
    from_min=16,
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

XML19_KANBAN_BOX = RuleDefinition(
    rule_id="XML19-KANBAN-BOX-001",
    title="Legacy Kanban t-name='kanban-box' QWeb template",
    explanation=(
        "Since Odoo 18, Kanban views use t-name='card' instead of the legacy t-name='kanban-box' template."
    ),
    suggestion="Migrate Kanban template from t-name='kanban-box' to the Odoo 18/19 t-name='card' structure.",
    observation_kinds=("KANBAN_TEMPLATE",),
    packs=("17_to_18",),
    from_min=16,
    from_max=17,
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

PY17_ORM_NAME_GET = RuleDefinition(
    rule_id="PY17-ORM-NAME-GET-001",
    title="Deprecated/removed name_get() method on ORM model",
    explanation=(
        "Since Odoo 17, name_get() is deprecated in favor of computing 'display_name' via "
        "_compute_display_name(), and is removed in Odoo 19."
    ),
    suggestion="Replace name_get() with @api.depends(...) def _compute_display_name(self).",
    observation_kinds=("FUNCTION",),
    packs=("16_to_17",),
    from_min=16,
    from_max=16,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BEHAVIOR,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="py_name_get",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_name_get.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_compute_display_name.py",
        "tests/fixtures/negative/py_api_model.py",
    ),
)

PY19_ORM_SQL_CONSTRAINTS = RuleDefinition(
    rule_id="PY19-ORM-SQL-CONSTRAINTS-001",
    title="Deprecated _sql_constraints list on ORM model in Odoo 19",
    explanation=(
        "In Odoo 19, the legacy _sql_constraints class attribute is deprecated in favor of "
        "declarative models.Constraint attributes."
    ),
    suggestion="Migrate _sql_constraints entries to models.Constraint class attributes.",
    observation_kinds=("MODEL_SQL_CONSTRAINTS",),
    packs=("18_to_19",),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.DEPRECATION,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="py_sql_constraints",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_sql_constraints.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_constraint_class.py",
        "tests/fixtures/negative/py_api_model.py",
    ),
)


XML19_VIEW_MODEL_RENAMED = RuleDefinition(
    rule_id="XML19-VIEW-MODEL-RENAMED-001",
    title="View model references renamed Odoo 19 model",
    explanation=(
        "An ir.ui.view record specifies a model that was renamed in Odoo 19 (e.g. 'hr.contract' -> 'hr.version')."
    ),
    suggestion="Update the view model to its Odoo 19 replacement.",
    observation_kinds=("VIEW_MODEL",),
    packs=("target_19",),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_RECORD_REF_REMAP = RuleDefinition(
    rule_id="XML19-RECORD-REF-REMAP-001",
    title="XML record ref or groups attribute references obsolete XML ID",
    explanation=(
        "An XML element references an XML ID or group that was moved or renamed in Odoo 19 (e.g. 'hr_contract.model_hr_contract' -> 'hr.model_hr_version')."
    ),
    suggestion="Update the ref or groups attribute to the Odoo 19 XML ID.",
    observation_kinds=("XML_FIELD_REF", "XML_ELEMENT_GROUPS"),
    packs=("target_19",),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_FIELD_EVAL_BARE_REF = RuleDefinition(
    rule_id="XML19-FIELD-EVAL-BARE-REF-001",
    title="XML field uses bare record ID in eval instead of ref()",
    explanation=(
        "An XML field passes an identifier to eval='...' without wrapping it in ref(), causing a NameError at runtime. "
        "For relational references, use ref='...' instead."
    ),
    suggestion="Change eval='...' to ref='...'.",
    observation_kinds=("XML_FIELD_EVAL_BARE_REF",),
    packs=("target_19", "common"),
    from_min=16,
    from_max=18,
    to_min=19,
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


def _eval_xml_view_field_rename(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match XML_FIELD or VIEW_NODE in views/subviews using renamed or removed Odoo 19 core fields."""
    obs_ctx = observation.context or {}
    if not obs_ctx.get("view_arch") or obs_ctx.get("record_model") != "ir.ui.view":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside an ir.ui.view arch.")

    view_model = _resolve_effective_xml_view_model(obs_ctx, context, target_index) or ""
    if not view_model:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="View model is unknown.")

    data = observation.data or {}
    if observation.kind == "VIEW_NODE":
        decorations = data.get("decorations") or {}
        if view_model == "stock.move" and any("scrapped" in str(v) for v in decorations.values()):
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
        if view_model == "stock.move" and field_name == "scrapped":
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
        replacement = DIRECT_RENAMED_FIELDS.get((view_model, field_name))
        if replacement:
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason=f"View field '{field_name}' on '{view_model}' was renamed to '{replacement}' in Odoo 19.",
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

    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a renamed or removed view field.")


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


def _eval_xml_res_config_settings(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match RES_CONFIG_SETTINGS_LEGACY observations on res.config.settings views."""
    if observation.kind != "RES_CONFIG_SETTINGS_LEGACY":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a RES_CONFIG_SETTINGS_LEGACY observation.")
    data = observation.data or {}
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            "res.config.settings view uses legacy Bootstrap settings layout "
            "(app_settings_block / o_settings_container / o_setting_box / <div position='...'>) "
            "instead of Odoo 19 <app>, <block>, and <setting> tags."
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
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="The <report> XML shortcut tag was removed in Odoo 19; use <record model='ir.actions.report'> instead.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Detected deprecated <report> XML tag.",
                details=data,
            ),
        ),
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
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=(
                "stock.view_picking_form no longer defines an inline <form> inside move_ids_without_package / move_ids in Odoo 19. "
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
    if inherit_id == "account_reports.filter_info_template":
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


def _eval_manifest_xml_inherit_depend(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match VIEW_INHERIT_ID where the parent XMLID's external module is missing from the addon's declared manifest dependencies."""
    if observation.kind != "VIEW_INHERIT_ID":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a VIEW_INHERIT_ID observation.")
    parent_xmlid = str((observation.data or {}).get("parent_xmlid") or "").strip()
    if "." not in parent_xmlid:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Same-module XMLID.")
    ext_mod = parent_xmlid.split(".", 1)[0]
    if not ext_mod or ext_mod == observation.module or ext_mod == "base":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Same module or base.")

    project_deps_map = context.get("project_dependencies") or {}
    if observation.module not in project_deps_map:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No manifest dependency context for module.")

    declared_deps = set(project_deps_map.get(observation.module) or ())
    visible_deps = set(declared_deps) | {"base", observation.module}
    if target_index is not None:
        for dep in declared_deps:
            visible_deps.update(target_index.module_dependency_closure(dep))

    if ext_mod not in visible_deps:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=(
                f"XML view/template inherits from '{parent_xmlid}', but module '{ext_mod}' is not declared in "
                f"'{observation.module}/__manifest__.py' depends ({sorted(declared_deps)})."
            ),
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"External inherit_id '{parent_xmlid}' requires module '{ext_mod}' in manifest 'depends'.",
                    details={
                        "parent_xmlid": parent_xmlid,
                        "missing_dependency": ext_mod,
                        "declared_dependencies": sorted(declared_deps),
                    },
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Parent view module is in dependency closure.")


def _eval_py_create_model_multi(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match legacy single-dict create(self, vals) overrides on Odoo models in Odoo 19."""
    if observation.kind != "FUNCTION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FUNCTION observation.")
    data = observation.data or {}
    if data.get("name") != "create":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Function is not 'create'.")
    create_pattern = data.get("create_pattern")
    if not create_pattern:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Already batch-safe or not a model create override.")
    param_name = data.get("create_param") or "vals"
    obs_ctx = observation.context or {}
    model_name = obs_ctx.get("model_name") or obs_ctx.get("class") or "model"

    if create_pattern == "complex":
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=(
                f"Legacy create(self, {param_name}) on '{model_name}' uses single-dict logic with interleaved or complex "
                f"pre/post-super operations that cannot be mechanically wrapped in a batch loop. "
                "Refactor manually to @api.model_create_multi def create(self, vals_list)."
            ),
            target_context={
                "model": model_name,
                "create_pattern": create_pattern,
                "create_param": param_name,
                "fix_policy": FixPolicy.MANUAL,
                "fix_risk": FixRisk.SEMANTIC,
            },
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Complex legacy create(self, {param_name}) detected on '{model_name}'.",
                    details={"model": model_name, "create_pattern": create_pattern, "create_param": param_name},
                ),
            ),
        )

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"Legacy create(self, {param_name}) on '{model_name}' expects a single dict; in Odoo 19, BaseModel.create "
            "passes vals_list (list of dicts) and requires @api.model_create_multi."
        ),
        target_context={
            "model": model_name,
            "create_pattern": create_pattern,
            "create_param": param_name,
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Legacy create(self, {param_name}) pattern '{create_pattern}' detected on '{model_name}'.",
                details={"model": model_name, "create_pattern": create_pattern, "create_param": param_name},
            ),
        ),
    )


def _eval_py_ir_sequence_get(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed self.env['ir.sequence'].get(...) calls in Odoo 19."""
    if observation.kind != "CALL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CALL observation.")
    data = observation.data or {}
    args = data.get("arguments") if "arguments" in data else data.get("args")
    kwargs = data.get("keywords") if "keywords" in data else data.get("kwargs")
    method = data.get("method") or data.get("func")
    if (
        method == "get"
        and data.get("resolved_model") == "ir.sequence"
        and len(args or ()) == 1
        and not kwargs
    ):
        code_arg = (args or ("",))[0]
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=(
                f"ir.sequence.get({code_arg}) was removed in Odoo 19; use ir.sequence.next_by_code({code_arg}) instead."
            ),
            target_context={
                "model": "ir.sequence",
                "old_method": "get",
                "new_method": "next_by_code",
                "code_arg": code_arg,
            },
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Call to removed method env['ir.sequence'].get({code_arg}).",
                    details={"model": "ir.sequence", "code_arg": code_arg},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ir.sequence.get(code) call.")


XML19_VIEW_FIELD_RENAME = RuleDefinition(
    rule_id="XML19-VIEW-FIELD-RENAME-001",
    title="XML view or subview uses renamed or removed Odoo 19 core field",
    explanation=(
        "An ir.ui.view or embedded relational subview references a core field that was renamed "
        "(e.g. product_uom -> product_uom_id, taxes_id -> tax_ids on purchase.order.line; quantity_done -> quantity on stock.move) "
        "or removed (stock.move.scrapped) in Odoo 19."
    ),
    suggestion="Rename the view field to its Odoo 19 name or remove obsolete stock.move.scrapped references.",
    observation_kinds=("XML_FIELD", "VIEW_NODE"),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_ACT_WINDOW_TARGET_INLINE = RuleDefinition(
    rule_id="XML19-ACT-WINDOW-TARGET-INLINE-001",
    title="Obsolete target='inline' on ir.actions.act_window in Odoo 19",
    explanation=(
        "The 'inline' target mode on ir.actions.act_window is obsolete in Odoo 19; standard actions open in the 'current' target."
    ),
    suggestion="Remove <field name='target'>inline</field> from the ir.actions.act_window record.",
    observation_kinds=("ACT_WINDOW_TARGET",),
    packs=("18_to_19", "target_19"),
    from_min=16,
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

XML19_RES_CONFIG_SETTINGS = RuleDefinition(
    rule_id="XML19-RES-CONFIG-SETTINGS-001",
    title="Legacy res.config.settings Bootstrap layout in Odoo 19",
    explanation=(
        "In Odoo 17–19, res.config.settings views replaced legacy Bootstrap containers "
        "(div.app_settings_block, div.o_settings_container, div.o_setting_box, div.o_setting_left_pane, div.o_setting_right_pane) "
        "with semantic <app>, <block>, and <setting> components."
    ),
    suggestion="Convert legacy res.config.settings HTML containers and XPath locators to <app>, <block>, and <setting> tags.",
    observation_kinds=("RES_CONFIG_SETTINGS_LEGACY",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_REPORT_TAG = RuleDefinition(
    rule_id="XML19-REPORT-TAG-001",
    title="Removed <report> XML shortcut tag in Odoo 19",
    explanation=(
        "The legacy <report .../> XML shortcut tag was removed from Odoo's RNG schema and convert.py parser in Odoo 19."
    ),
    suggestion="Convert <report .../> into an explicit <record id='...' model='ir.actions.report'> definition.",
    observation_kinds=("REPORT_TAG",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_PICKING_INLINE_MOVE_FORM = RuleDefinition(
    rule_id="XML19-PICKING-INLINE-MOVE-FORM-001",
    title="XPath targets removed inline <form> inside stock.picking move_ids in Odoo 19",
    explanation=(
        "In Odoo 19, stock.view_picking_form no longer defines an inline <form> subview inside move_ids_without_package / move_ids. "
        "Detailed stock move form operations are handled by stock.view_stock_move_operations."
    ),
    suggestion="Move custom fields to inherit 'stock.view_stock_move_operations' or the list subview, or remove the obsolete view from __manifest__.py.",
    observation_kinds=("XPATH",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_ACCOUNT_REPORTS_TEMPLATE = RuleDefinition(
    rule_id="XML19-ACCOUNT-REPORTS-TEMPLATE-001",
    title="QWeb template inherits removed or refactored account_reports template in Odoo 19",
    explanation=(
        "In Odoo 17–19, account_reports replaced server-side QWeb search templates (account_reports.search_template*) "
        "with OWL components (AccountReportFilters), and replaced account_reports.filter_info_template with "
        "account_reports.pdf_export_filters."
    ),
    suggestion=(
        "For search_template*: migrate the filter to an OWL component extension or unlink the legacy XML file from __manifest__.py. "
        "For filter_info_template: inherit 'account_reports.pdf_export_filters' and read filter values from the 'filters' dict."
    ),
    observation_kinds=("QWEB_TEMPLATE",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_QWEB_DESTRUCTIVE_PAGE_REPLACE = RuleDefinition(
    rule_id="XML19-QWEB-DESTRUCTIVE-PAGE-REPLACE-001",
    title="Extension QWeb report template replaces entire .page container without primary='True'",
    explanation=(
        "A QWeb <template> with a distinct ID inherits a base report template without primary='True' and replaces "
        "//div[@class='page'] or //div[hasclass('page')]. In Odoo 19, this overwrites the parent report layout globally "
        "and breaks downstream XPath hooks (such as div[@name='address_same_block'])."
    ),
    suggestion="Add primary='True' to the <template> if it is a standalone report template, and use hasclass('page') in the XPath.",
    observation_kinds=("XPATH",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

MAN19_DEP_XML_INHERIT = RuleDefinition(
    rule_id="MAN19-DEP-XML-INHERIT-001",
    title="XML view or template inherits from external module missing from manifest 'depends'",
    explanation=(
        "An XML view or QWeb template references an external module in inherit_id='module.xml_id', "
        "but that module is not present in the addon's __manifest__.py 'depends' closure."
    ),
    suggestion="Add the inherited view's module to 'depends' in __manifest__.py.",
    observation_kinds=("VIEW_INHERIT_ID",),
    packs=("common", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="manifest_xml_inherit_depend",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_inherit_missing.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_inherit_valid.xml",),
)

PY19_CREATE_MODEL_MULTI = RuleDefinition(
    rule_id="PY19-CREATE-MODEL-MULTI-001",
    title="Legacy single-dict create(self, vals) override on Odoo model in Odoo 19",
    explanation=(
        "In Odoo 19, BaseModel.create enforces batch creation via @api.model_create_multi and passes vals_list "
        "(a list of dicts) instead of a single dict. Legacy @api.model def create(self, vals) overrides raise "
        "ValueError or TypeError during module installation, data loading, or record creation."
    ),
    suggestion=(
        "Decorate create with @api.model_create_multi, accept vals_list, iterate over vals_list for pre-super dict "
        "mutations, and iterate over created records for post-super singleton operations."
    ),
    observation_kinds=("FUNCTION",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="py_create_model_multi",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_008_batch_create/before/models/sale_order.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_008_batch_create/after/models/sale_order.py",),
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
            "Odoo 19 batched ir_model_data upsert fails on duplicate (module, name) in the same batch."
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


def _eval_py_relational_missing_comodel(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match relational FIELD observations without comodel_name or related on a _name-only model."""
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD observation.")
    data = observation.data or {}
    field_type = data.get("type")
    if field_type not in ("Many2one", "One2many", "Many2many"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a relational field.")
    if data.get("has_comodel_arg"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field specifies comodel or related.")
    obs_ctx = observation.context or {}
    model_name = obs_ctx.get("model_name")
    has_inherit = obs_ctx.get("has_inherit", False)
    if not model_name or has_inherit:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field is on an inherited or unknown model.")
    field_name = data.get("name") or ""
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"Relational field '{model_name}.{field_name}' ({field_type}) does not specify 'comodel_name' or 'related', "
            "causing AssertionError: unknown comodel_name '???' during registry setup."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"fields.{field_type}() on _name='{model_name}' without comodel_name or related.",
                details={"model": model_name, "field": field_name, "field_type": field_type},
            ),
        ),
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
        if ident in model_proj_fields:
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
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"External record update targets '{xmlid}', which does not exist in Odoo 19 target module '{target_module}'.",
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
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Deprecated <act_window id='{xmlid}'/> XML shortcut tag is invalid in Odoo 19 RelaxNG schema.",
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Found deprecated <act_window/> element '{xmlid}'.",
                details=dict(data),
            ),
        ),
    )


PY19_IR_SEQUENCE_GET = RuleDefinition(
    rule_id="PY19-IR-SEQUENCE-GET-001",
    title="Removed ir.sequence.get() method call in Odoo 19",
    explanation=(
        "The deprecated ir.sequence.get(sequence_code) wrapper was removed in Odoo 19; calling "
        "self.env['ir.sequence'].get(...) raises AttributeError: 'ir.sequence' object has no attribute 'get'."
    ),
    suggestion="Replace self.env['ir.sequence'].get(code) with self.env['ir.sequence'].next_by_code(code).",
    observation_kinds=("CALL",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="py_ir_sequence_get",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_008_batch_create/before/models/sale_order.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_008_batch_create/after/models/sale_order.py",),
)

CSV19_ACL_DUPLICATE_ID = RuleDefinition(
    rule_id="CSV19-ACL-DUPLICATE-ID-001",
    title="Duplicate external ID in CSV data/ACL file",
    explanation=(
        "Odoo 19 batches ir_model_data inserts with PostgreSQL ON CONFLICT (module, name) DO UPDATE. "
        "Having duplicate 'id' rows in the same CSV file (e.g., ir.model.access.csv) causes a fatal "
        "ON CONFLICT DO UPDATE command cannot affect row a second time error."
    ),
    suggestion="Ensure every row in the CSV file has a unique external 'id' (e.g., suffix by group).",
    observation_kinds=("CSV_DUPLICATE_XMLID",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="csv_duplicate_xmlid",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_011_csv_acl_duplicate_id/before/security/ir.model.access.csv",),
    negative_fixtures=("tests/fixtures/incidents/inc_011_csv_acl_duplicate_id/after/security/ir.model.access.csv",),
)

PY19_RELATIONAL_MISSING_COMODEL = RuleDefinition(
    rule_id="PY19-RELATIONAL-MISSING-COMODEL-001",
    title="Relational field on new model missing comodel_name",
    explanation=(
        "A Many2one, One2many, or Many2many field on a model declaring '_name' without '_inherit' must "
        "specify a comodel_name (or 'related'). Otherwise Odoo raises AssertionError: unknown comodel_name '???'."
    ),
    suggestion="Specify the target comodel_name (e.g., 'res.company') or 'related' on the field.",
    observation_kinds=("FIELD",),
    packs=("16_to_17", "17_to_18", "18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="py_relational_missing_comodel",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_012_py_relational_missing_comodel/before/models/demo.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_012_py_relational_missing_comodel/after/models/demo.py",),
)

XML19_VIEW_EXPR_FIELD_MISSING = RuleDefinition(
    rule_id="XML19-VIEW-EXPR-FIELD-MISSING-001",
    title="View modifier expression references a field absent from the Odoo 19 target model",
    explanation=(
        "An Odoo 17+ inline modifier expression (invisible, readonly, required, column_invisible) "
        "references a field name not present on the resolved Odoo 19 model."
    ),
    suggestion="Update or remove the missing field reference in the view modifier expression.",
    observation_kinds=("XML_VIEW_EXPR_IDENTIFIERS",),
    packs=("target_19", "18_to_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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
    from_min=16,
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

XML19_RECORD_UPDATE_MISSING = RuleDefinition(
    rule_id="XML19-RECORD-UPDATE-MISSING-001",
    title="XML record updates an external XMLID absent in Odoo 19",
    explanation=(
        "A <record id='module.xmlid'> statement attempts to update a core Odoo record that was removed "
        "or renamed in Odoo 19, causing ParseError: Cannot update missing record."
    ),
    suggestion="Remove or retarget the <record> update to a valid Odoo 19 XMLID.",
    observation_kinds=("XML_RECORD_UPDATE_EXT",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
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

XML19_ACT_WINDOW_SHORTCUT = RuleDefinition(
    rule_id="XML19-ACT-WINDOW-SHORTCUT-001",
    title="Deprecated <act_window> XML shortcut tag removed in Odoo 19",
    explanation=(
        "The <act_window/> XML shortcut element was removed from Odoo 19's RelaxNG import schema, "
        "causing AssertionError: Element odoo has extra content: record during XML loading."
    ),
    suggestion=(
        "Convert <act_window/> to <record id='...' model='ir.actions.act_window'> with explicit "
        "<field name='...'/> elements (mapping binding_model to binding_model_id ref)."
    ),
    observation_kinds=("XML_ACT_WINDOW_SHORTCUT",),
    packs=("18_to_19", "target_19"),
    from_min=16,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="xml_act_window_shortcut",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_016_xml_act_window_shortcut/before/views/action.xml",),
    negative_fixtures=("tests/fixtures/incidents/inc_016_xml_act_window_shortcut/after/views/action.xml",),
)


# ═══════════════════════════════════════════════════════════════════════════
# Collections and Registries
# ═══════════════════════════════════════════════════════════════════════════

STARTER_RULES: tuple[RuleDefinition, ...] = (
    XML19_DESCRIPTION_XML_DECLARATION,
    PY16_DECORATOR_API_ONE,
    PY16_DECORATOR_API_MULTI,
    PY19_ROUTE_TYPE_JSON,
    PY19_OSV_IMPORT,
    PY16_FIELD_PARAM_SELECT,
    PY17_FIELD_PARAM_STATES,
    XML18_TREE_TO_LIST,
    XML17_LEGACY_ATTRS,
    XML17_LEGACY_STATES,
    MAN19_MISSING_DEPEND,
    MAN19_VERSION_PREFIX,
    JS17_ODOO_DEFINE,
    JS17_REQUIRE,
    XML19_VIEW_INHERIT_MISSING,
    XML19_VIEW_XPATH_BROKEN,
    XML19_VIEW_ACTION_REF_QUALIFY,
    XML19_QWEB_CORE_XMLID_OVERRIDE,
    PY19_MODEL_INHERIT_MISSING,
    XML18_ACT_VIEW_MODE_TREE,
    XML18_VIEW_TYPE_TREE,
    PY18_ACT_VIEW_MODE_TREE,
    PY19_FIELD_PARAM_BOOL_STRING,
    XML18_VIEW_CHATTER,
    XML19_SEARCH_GROUP,
    XML19_CRON_NUMBERCALL,
    XML19_CRON_DOALL,
    XML19_REMOVED_GROUP_FIELDS,
    XML19_RES_GROUPS_CATEGORY_HIDDEN,
    XML19_FIELD_GROUPS_ID,
    XML19_RES_GROUPS_USERS,
    XML19_KANBAN_BOX,
    PY17_ORM_NAME_GET,
    PY19_ORM_SQL_CONSTRAINTS,
    PY19_DECIMAL_PRECISION_IMPORT,
    PY19_WARNING_EXCEPTION_IMPORT,
    PY19_TOOLS_EMAIL_RE_IMPORT,
    PY19_MODEL_STOCK_VALUATION_LAYER,
    XML19_VIEW_STOCK_VALUATION_LAYER,
    PY19_BEHAVIOR_STOCK_VALUATION_LAYER,
    XML19_VIEW_MODEL_RENAMED,
    XML19_RECORD_REF_REMAP,
    XML19_FIELD_EVAL_BARE_REF,
    PY19_FIELD_UOM_CATEGORY,
    XML19_VIEW_UOM_CATEGORY,
    PY19_FIELD_UNKNOWN_COMODEL,
    MAN19_DEP_COMODEL_MISSING,
    PY19_METHOD_CLEAR_CACHES,
    PY19_PAYSLIP_CONTRACT_ID,
    PY19_EMPLOYEE_CONTRACT_ID,
    PY19_METHOD_OVERRIDE_SIGNATURE,
    PY19_STOCK_QUANT_APPLY_INVENTORY,
    PY19_STOCK_QUANT_INVENTORY_MOVE_VALUES,
    PY19_ACCOUNT_REPORT_GET_LINES,
    PY19_DIRECT_RENAMED_FIELD_ACCESS,
    PY19_AMBIGUOUS_RENAMED_FIELD,
    PY19_SQL_SCHEMA_REFERENCE,
    PY19_REMOVED_OR_MOVED_METHOD,
    XML19_VIEW_FIELD_MISSING,
    PY19_REMOVED_CORE_FIELD,
    PY19_UNKNOWN_FIELD_PARAMETER,
    PY19_INCONSISTENT_COMPUTE_STORE,
    PY19_API_DEPENDS_RENAMED_PATH,
    PY17_STOCK_MOVE_LINE_QTY_DONE,
    PY18_PURCHASE_ORDER_LINE_UOM,
    XML19_VIEW_FIELD_RENAME,
    XML19_ACT_WINDOW_TARGET_INLINE,
    XML19_RES_CONFIG_SETTINGS,
    XML19_REPORT_TAG,
    XML19_PICKING_INLINE_MOVE_FORM,
    XML19_ACCOUNT_REPORTS_TEMPLATE,
    XML19_QWEB_DESTRUCTIVE_PAGE_REPLACE,
    MAN19_DEP_XML_INHERIT,
    PY19_CREATE_MODEL_MULTI,
    PY19_IR_SEQUENCE_GET,
    CSV19_ACL_DUPLICATE_ID,
    PY19_RELATIONAL_MISSING_COMODEL,
    XML19_VIEW_EXPR_FIELD_MISSING,
    CSV19_ACL_REMOVED_MODEL,
    XML19_RECORD_UPDATE_MISSING,
    XML19_ACT_WINDOW_SHORTCUT,
)

CUSTOM_EVALUATOR_BINDINGS: dict[str, Any] = {
    "api_decorator": _eval_api_decorator,
    "route_type_json": _eval_route_type_json,
    "osv_import": _eval_osv_import,
    "decimal_precision_import": _eval_decimal_precision_import,
    "warning_exception_import": _eval_warning_exception_import,
    "tools_email_re_import": _eval_tools_email_re_import,
    "method_clear_caches": _eval_method_clear_caches,
    "payslip_contract_id": _eval_payslip_contract_id,
    "employee_contract_id": _eval_employee_contract_id,
    "method_override_signature": _eval_method_override_signature,
    "stock_quant_apply_inventory_signature": _eval_stock_quant_apply_inventory_signature,
    "stock_quant_inventory_move_values_signature": _eval_stock_quant_inventory_move_values_signature,
    "account_report_get_lines_signature": _eval_account_report_get_lines_signature,
    "direct_renamed_field_access": _eval_direct_renamed_field_access,
    "ambiguous_renamed_field": _eval_ambiguous_renamed_field,
    "sql_schema_reference": _eval_sql_schema_reference,
    "removed_or_moved_method": _eval_removed_or_moved_method,
    "xml_missing_field": _eval_xml_missing_field,
    "removed_core_field": _eval_removed_core_field,
    "unknown_field_parameter": _eval_unknown_field_parameter,
    "inconsistent_compute_store": _eval_inconsistent_compute_store,
    "api_depends_renamed_path": _eval_api_depends_renamed_path,
    "stock_move_line_qty_done": _eval_stock_move_line_qty_done,
    "purchase_order_line_uom": _eval_purchase_order_line_uom,
    "stock_valuation_layer_model": _eval_stock_valuation_layer_model,
    "stock_valuation_layer_view": _eval_stock_valuation_layer_view,
    "neutralized_stock_valuation_layer": _eval_neutralized_stock_valuation_layer,
    "uom_category_field": _eval_uom_category_field,
    "xml_uom_category_field": _eval_xml_uom_category_field,
    "field_unknown_comodel": _eval_field_unknown_comodel,
    "manifest_comodel_depend": _eval_manifest_comodel_depend,
    "xml_view_model_renamed": _eval_xml_view_model_renamed,
    "xml_record_ref_remap": _eval_xml_record_ref_remap,
    "xml_view_id_eval_bare": _eval_xml_view_id_eval_bare,
    "field_param_select": _eval_field_param_select,
    "field_param_states": _eval_field_param_states,
    "tree_view_node": _eval_tree_view_node,
    "legacy_attrs": _eval_legacy_attrs,
    "legacy_states": _eval_legacy_states,
    "manifest_missing_dep": _eval_manifest_missing_dep,
    "manifest_version_prefix": _eval_manifest_version_prefix,
    "js_legacy_define": _eval_js_legacy_define,
    "js_legacy_require": _eval_js_legacy_require,
    "view_inherit_missing": _eval_view_inherit_missing,
    "view_xpath_broken": _eval_view_xpath_broken,
    "unqualified_view_action_ref": _eval_unqualified_view_action_ref,
    "core_qweb_override": _eval_core_qweb_override,
    "model_inherit_missing": _eval_model_inherit_missing,
    "xml_act_view_mode_tree": _eval_xml_act_view_mode_tree,
    "xml_view_type_tree": _eval_xml_view_type_tree,
    "py_act_view_mode_tree": _eval_py_act_view_mode_tree,
    "py_field_param_bool_string": _eval_py_field_param_bool_string,
    "xml_view_chatter": _eval_xml_view_chatter,
    "xml_search_group": _eval_xml_search_group,
    "xml_cron_numbercall": _eval_xml_cron_numbercall,
    "xml_cron_doall": _eval_xml_cron_doall,
    "xml_removed_groups_fields": _eval_xml_removed_groups_fields,
    "xml_kanban_box": _eval_xml_kanban_box,
    "py_name_get": _eval_py_name_get,
    "py_sql_constraints": _eval_py_sql_constraints,
    "xml_view_field_rename": _eval_xml_view_field_rename,
    "xml_act_window_target_inline": _eval_xml_act_window_target_inline,
    "xml_res_config_settings": _eval_xml_res_config_settings,
    "xml_report_tag": _eval_xml_report_tag,
    "xml_picking_inline_move_form": _eval_xml_picking_inline_move_form,
    "xml_account_reports_template": _eval_xml_account_reports_template,
    "xml_qweb_destructive_page_replace": _eval_xml_qweb_destructive_page_replace,
    "manifest_xml_inherit_depend": _eval_manifest_xml_inherit_depend,
    "py_create_model_multi": _eval_py_create_model_multi,
    "py_ir_sequence_get": _eval_py_ir_sequence_get,
    "csv_duplicate_xmlid": _eval_csv_duplicate_xmlid,
    "py_relational_missing_comodel": _eval_py_relational_missing_comodel,
    "xml_view_expr_field_missing": _eval_xml_view_expr_field_missing,
    "csv_removed_model_ref": _eval_csv_removed_model_ref,
    "xml_record_update_missing": _eval_xml_record_update_missing,
    "xml_act_window_shortcut": _eval_xml_act_window_shortcut,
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
