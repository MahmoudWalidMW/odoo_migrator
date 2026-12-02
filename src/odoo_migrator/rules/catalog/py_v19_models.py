"""Domain-grouped migration rules and evaluators (py_v19_models)."""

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
from .py_imports_api import _eval_method_override_signature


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
    evaluator_id="stock_valuation_layer_model",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_stock_valuation_layer.py",),
    negative_fixtures=("tests/fixtures/negative/py_model_inherit_valid.py",),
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
    from_min=14,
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
    evaluator_id="uom_category_field",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_uom_category.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)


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
    evaluator_id="payslip_contract_id",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/py_payslip_contract.py",
    ),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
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
    evaluator_id="stock_quant_apply_inventory_signature",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_method_signature_drift.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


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


PY19_STOCK_QUANT_INVENTORY_MOVE_VALUES = RuleDefinition(
    rule_id="PY19-STOCK-QUANT-INVENTORY-MOVE-VALUES-001",
    title="Update stock.quant inventory move signature",
    explanation=(
        "Since Odoo 17, stock.quant._get_inventory_move_values() replaced the legacy out argument "
        "with package_id and package_dest_id when building inventory moves."
    ),
    suggestion="Replace out=False with package_id/package_dest_id and forward both arguments to super().",
    observation_kinds=("FUNCTION",),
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
    evaluator_id="stock_quant_inventory_move_values_signature",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_method_signature_drift.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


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


PY19_ACCOUNT_REPORT_GET_LINES = RuleDefinition(
    rule_id="PY19-ACCOUNT-REPORT-GET-LINES-001",
    title="Update account.report._get_lines signature",
    explanation=(
        "Since Odoo 17, account.report._get_lines() accepts a 'warnings' parameter. "
        "A legacy override without warnings=None raises TypeError: _get_lines() got an unexpected keyword argument 'warnings'."
    ),
    suggestion="Add warnings=None to the override signature and forward warnings through to super().",
    observation_kinds=("FUNCTION",),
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
    evaluator_id="account_report_get_lines_signature",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_account_report_get_lines.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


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
    packs=("common", "target_17", "target_18", "target_19", "16_to_17", "17_to_18", "18_to_19"),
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
    evaluator_id="stock_move_line_qty_done",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_stock_qty_access.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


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
    evaluator_id="purchase_order_line_uom",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_purchase_order_line_uom.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


def _eval_payment_ref_memo(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match proven account.payment '.ref' attribute reads for SAFE_AUTO rename to '.memo'."""
    if observation.kind != "ATTRIBUTE_ACCESS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ATTRIBUTE_ACCESS observation.")
    data = observation.data or {}
    base = str(data.get("base") or "")
    if data.get("attribute") != "ref" or data.get("resolved_model") != "account.payment":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven account.payment '.ref' access.")
    if base == "env" or base.endswith(".env"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="env.ref() is an Odoo Environment method, not a model field.")
    project_fields = context.get("project_fields") or {}
    if "ref" in project_fields.get("account.payment", ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field 'ref' is declared in custom project.")
    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"account.payment.ref was renamed to memo in Odoo {target_version}.",
        target_context={
            "model": "account.payment",
            "old_field": "ref",
            "target_field": "memo",
            "base": data.get("base"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Attribute '.ref' accessed on proven 'account.payment' recordset.",
                details={"model": "account.payment", "base": data.get("base"), "attribute": "ref"},
            ),
        ),
    )


PY19_PAYMENT_REF_MEMO = RuleDefinition(
    rule_id="PY19-PAYMENT-REF-MEMO-001",
    title="account.payment.ref renamed to memo in Odoo 18+",
    explanation=(
        "Since Odoo 18, the 'ref' field on 'account.payment' was renamed to 'memo'; reading '.ref' on an "
        "account.payment recordset raises AttributeError at runtime."
    ),
    suggestion="Replace '.ref' with '.memo' on proven account.payment recordsets.",
    observation_kinds=("ATTRIBUTE_ACCESS",),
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
    evaluator_id="payment_ref_memo",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_account_deprecated(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match proven account.account '.deprecated' attribute reads for SAFE_AUTO rewrite to 'not .active'."""
    if observation.kind != "ATTRIBUTE_ACCESS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ATTRIBUTE_ACCESS observation.")
    data = observation.data or {}
    if data.get("attribute") != "deprecated" or data.get("resolved_model") != "account.account":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven account.account '.deprecated' access.")
    project_fields = context.get("project_fields") or {}
    if "deprecated" in project_fields.get("account.account", ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field 'deprecated' is declared in custom project.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="account.account.deprecated was removed in Odoo 19 in favor of inverted 'active'.",
        target_context={
            "model": "account.account",
            "old_field": "deprecated",
            "target_field": "active",
            "base": data.get("base"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Attribute '.deprecated' accessed on proven 'account.account' recordset.",
                details={"model": "account.account", "base": data.get("base"), "attribute": "deprecated"},
            ),
        ),
    )


PY19_ACCOUNT_DEPRECATED = RuleDefinition(
    rule_id="PY19-ACCOUNT-DEPRECATED-001",
    title="account.account.deprecated replaced by inverted active in Odoo 19",
    explanation=(
        "In Odoo 19, the 'deprecated' boolean field on 'account.account' was removed in favor of standard "
        "archiving via 'active' (deprecated == not active)."
    ),
    suggestion="Replace 'account.deprecated' with 'not account.active' (and 'not account.deprecated' with 'account.active').",
    observation_kinds=("ATTRIBUTE_ACCESS",),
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
    evaluator_id="account_deprecated",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_product_type_storable(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match proven product `.type == 'product'` comparisons and domains for SAFE_AUTO rewrite to `is_storable`."""
    if observation.kind not in ("PRODUCT_TYPE_COMPARE", "PRODUCT_TYPE_DOMAIN"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a PRODUCT_TYPE_COMPARE or PRODUCT_TYPE_DOMAIN observation.")
    data = observation.data or {}
    if observation.kind == "PRODUCT_TYPE_DOMAIN":
        target_model = data.get("target_model")
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="In Odoo 18/19, product domain ('type', '=', 'product') was replaced by ('is_storable', '=', True).",
            target_context={
                "observation_kind": "PRODUCT_TYPE_DOMAIN",
                "target_model": target_model,
                "source_kind": data.get("source_kind"),
            },
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Product domain referencing ('type', '=', 'product') detected.",
                    details={"target_model": target_model, "source_kind": data.get("source_kind")},
                ),
            ),
        )
    resolved_model = data.get("resolved_model")
    if resolved_model not in {"product.product", "product.template"}:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven product recordset.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="In Odoo 18/19, product.type == 'product' was replaced by boolean field 'is_storable'.",
        target_context={
            "observation_kind": "PRODUCT_TYPE_COMPARE",
            "model": resolved_model,
            "op": data.get("op"),
            "base": data.get("base"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Comparison of '{resolved_model}.type' against 'product' detected.",
                details={"model": resolved_model, "base": data.get("base"), "op": data.get("op")},
            ),
        ),
    )


PY19_PRODUCT_TYPE_STORABLE = RuleDefinition(
    rule_id="PY19-PRODUCT-TYPE-STORABLE-001",
    title="product.type == 'product' replaced by is_storable in Odoo 18-19",
    explanation=(
        "In Odoo 18 and 19, product.template/product.product selection 'product' was removed from 'type' "
        "in favor of the boolean 'is_storable' field; comparing '.type == \"product\"' always evaluates to False."
    ),
    suggestion="Replace 'product.type == \"product\"' with 'product.is_storable' (and '!=' with 'not product.is_storable').",
    observation_kinds=("PRODUCT_TYPE_COMPARE", "PRODUCT_TYPE_DOMAIN"),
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
    evaluator_id="product_type_storable",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_picking_move_ids(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match proven stock.picking '.move_ids_without_package' / '.move_lines' reads for SAFE_AUTO rename to '.move_ids'."""
    if observation.kind != "ATTRIBUTE_ACCESS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ATTRIBUTE_ACCESS observation.")
    data = observation.data or {}
    attr = data.get("attribute")
    if attr not in {"move_ids_without_package", "move_lines"} or data.get("resolved_model") != "stock.picking":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven stock.picking legacy move_ids access.")
    target_version = int(context.get("target_version", 19))
    if attr == "move_ids_without_package" and target_version < 19:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="move_ids_without_package remains distinct before Odoo 19.")
    project_fields = context.get("project_fields") or {}
    if attr in project_fields.get("stock.picking", ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"Field '{attr}' is declared in custom project.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"stock.picking.{attr} was unified into move_ids in Odoo {target_version}.",
        target_context={
            "model": "stock.picking",
            "old_field": attr,
            "target_field": "move_ids",
            "base": data.get("base"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Attribute '.{attr}' accessed on proven 'stock.picking' recordset.",
                details={"model": "stock.picking", "base": data.get("base"), "attribute": attr},
            ),
        ),
    )


PY19_PICKING_MOVE_IDS = RuleDefinition(
    rule_id="PY19-PICKING-MOVE-IDS-001",
    title="stock.picking.move_ids_without_package / move_lines unified into move_ids",
    explanation=(
        "Legacy 'move_lines' (Odoo 16+) and 'move_ids_without_package' (Odoo 19) on 'stock.picking' "
        "were unified into 'move_ids'; accessing removed names raises AttributeError at runtime."
    ),
    suggestion="Replace legacy stock.picking move relation field accesses with '.move_ids'.",
    observation_kinds=("ATTRIBUTE_ACCESS",),
    packs=("common", "16_to_17", "18_to_19", "target_17", "target_18", "target_19"),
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
    evaluator_id="picking_move_ids",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_company_default_get(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match calls to removed res.company._company_default_get(...) for SAFE_AUTO rewrite to env.company."""
    if observation.kind != "CALL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CALL observation.")
    data = observation.data or {}
    if data.get("method") != "_company_default_get":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a _company_default_get() call.")
    if data.get("resolved_model") != "res.company":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Receiver is not proven to be res.company.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="res.company._company_default_get() was removed in Odoo 19 in favor of self.env.company.",
        target_context={
            "model": "res.company",
            "callee": data.get("callee"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Call to removed res.company._company_default_get() detected.",
                details={"callee": data.get("callee"), "model": "res.company"},
            ),
        ),
    )


PY19_COMPANY_DEFAULT_GET = RuleDefinition(
    rule_id="PY19-COMPANY-DEFAULT-GET-001",
    title="res.company._company_default_get() removed in Odoo 19",
    explanation=(
        "In Odoo 19, res.company._company_default_get() was removed. Use self.env.company (or env.company) instead."
    ),
    suggestion="Replace \"self.env['res.company']._company_default_get(...)\" with \"self.env.company\".",
    observation_kinds=("CALL",),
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
    evaluator_id="company_default_get",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_uom_category_compare(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match uom_a.category_id == uom_b.category_id on proven uom.uom recordsets for SAFE_AUTO rewrite."""
    if observation.kind != "UOM_CATEGORY_COMPARE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a UOM_CATEGORY_COMPARE observation.")
    data = observation.data or {}
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="uom.uom.category_id was removed in Odoo 19; use _has_common_reference() to compare UoM references.",
        target_context={
            "op": data.get("op"),
            "left_base": data.get("left_base"),
            "right_base": data.get("right_base"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Comparison of uom.uom.category_id across two UoM recordsets detected.",
                details=dict(data),
            ),
        ),
    )


PY19_UOM_CATEGORY_COMPARE = RuleDefinition(
    rule_id="PY19-UOM-CATEGORY-COMPARE-001",
    title="uom.uom.category_id comparison replaced by _has_common_reference() in Odoo 19",
    explanation=(
        "In Odoo 19, uom.category and uom.uom.category_id were removed. Comparing categories of two UoMs "
        "must use uom_a._has_common_reference(uom_b) with truthiness guards."
    ),
    suggestion="Replace 'uom_a.category_id == uom_b.category_id' with '(uom_a and uom_b and uom_a._has_common_reference(uom_b))'.",
    observation_kinds=("UOM_CATEGORY_COMPARE",),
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
    evaluator_id="uom_category_compare",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_invoice_widget_json_loads(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match json.loads() calls on account.move invoice_payments_widget / invoice_outstanding_credits_debits_widget."""
    if observation.kind != "INVOICE_WIDGET_JSON_LOADS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an INVOICE_WIDGET_JSON_LOADS observation.")
    data = observation.data or {}
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="account.move payment widget fields return dict/False instead of JSON str since Odoo 16+.",
        target_context=dict(data),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"json.loads() called on '{data.get('widget_field')}' which is already a dict/bool in Odoo {target_version}.",
                details=dict(data),
            ),
        ),
    )


PY19_INVOICE_WIDGET_JSON_LOADS = RuleDefinition(
    rule_id="PY19-INVOICE-WIDGET-JSON-LOADS-001",
    title="json.loads() on account.move payment widget (already dict/bool) in Odoo 16+",
    explanation=(
        "Since Odoo 16, account.move.invoice_payments_widget and invoice_outstanding_credits_debits_widget "
        "return a dict or False instead of a JSON string; calling json.loads() directly raises TypeError."
    ),
    suggestion="Guard json.loads(x) with '(json.loads(x) if isinstance(x, (str, bytes, bytearray)) else x)'.",
    observation_kinds=("INVOICE_WIDGET_JSON_LOADS",),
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
    evaluator_id="invoice_widget_json_loads",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_payment_action_cancel(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match .cancel() calls on proven account.payment recordsets for SAFE_AUTO rewrite to .action_cancel()."""
    if observation.kind != "CALL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CALL observation.")
    data = observation.data or {}
    if data.get("method") != "cancel" or data.get("resolved_model") != "account.payment":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven account.payment.cancel() call.")
    callee = str(data.get("callee") or "")
    if callee.startswith("super.") or callee == "cancel":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a recordset .cancel() call.")
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"account.payment.cancel() was renamed to action_cancel() in Odoo {target_version}.",
        target_context={"model": "account.payment", "callee": callee},
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Call to account.payment.cancel() detected.",
                details={"model": "account.payment", "callee": callee},
            ),
        ),
    )


PY19_PAYMENT_ACTION_CANCEL = RuleDefinition(
    rule_id="PY19-PAYMENT-ACTION-CANCEL-001",
    title="account.payment.cancel() renamed to action_cancel()",
    explanation=(
        "Since Odoo 14+, account.payment.cancel() is named action_cancel(); calling '.cancel()' on an account.payment "
        "recordset raises AttributeError."
    ),
    suggestion="Replace '.cancel()' with '.action_cancel()' on proven account.payment recordsets.",
    observation_kinds=("CALL",),
    packs=("common", "16_to_17", "18_to_19", "target_17", "target_18", "target_19"),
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
    evaluator_id="payment_action_cancel",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_sale_line_tax_id(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match proven sale.order.line '.tax_id' attribute accesses for SAFE_AUTO rename to '.tax_ids'."""
    if observation.kind != "ATTRIBUTE_ACCESS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ATTRIBUTE_ACCESS observation.")
    data = observation.data or {}
    if data.get("attribute") != "tax_id" or data.get("resolved_model") != "sale.order.line":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven sale.order.line '.tax_id' access.")
    project_fields = context.get("project_fields") or {}
    if "tax_id" in project_fields.get("sale.order.line", ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field 'tax_id' is declared in custom project.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="sale.order.line.tax_id was renamed to tax_ids in Odoo 19.",
        target_context={
            "model": "sale.order.line",
            "old_field": "tax_id",
            "target_field": "tax_ids",
            "base": data.get("base"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Attribute '.tax_id' accessed on proven 'sale.order.line' recordset.",
                details={"model": "sale.order.line", "base": data.get("base"), "attribute": "tax_id"},
            ),
        ),
    )


PY19_SALE_LINE_TAX_ID = RuleDefinition(
    rule_id="PY19-SALE-LINE-TAX-ID-001",
    title="sale.order.line.tax_id renamed to tax_ids in Odoo 19",
    explanation=(
        "In Odoo 19, the 'tax_id' field on 'sale.order.line' was renamed to 'tax_ids'; reading '.tax_id' "
        "raises AttributeError at runtime."
    ),
    suggestion="Replace '.tax_id' with '.tax_ids' on proven sale.order.line recordsets.",
    observation_kinds=("ATTRIBUTE_ACCESS",),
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
    evaluator_id="sale_line_tax_id",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_company_outstanding_account_fields(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect removed res.company outstanding payment account fields in Odoo 19 (MANUAL)."""
    data = observation.data or {}
    obs_ctx = observation.context or {}
    project_fields = context.get("project_fields") or {}
    field_name: str | None = None

    if observation.kind == "ATTRIBUTE_ACCESS":
        attr = data.get("attribute")
        resolved_model = data.get("resolved_model")
        if attr not in _REMOVED_COMPANY_OUTSTANDING_ACCOUNT_FIELDS:
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a removed res.company outstanding account field.")
        if resolved_model is not None and resolved_model != "res.company":
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Attribute receiver is not res.company.")
        if resolved_model is None and any(attr in fields for fields in project_fields.values()):
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field is declared in custom project addons.")
        if attr in project_fields.get("res.company", ()):
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field is declared on res.company in custom project addons.")
        field_name = attr
    elif observation.kind in {"FIELD_PATH_ACCESS", "XML_FIELD"}:
        candidate = data.get("field") or data.get("name") or data.get("attribute")
        path = str(data.get("path") or "")
        if not candidate and "." in path:
            candidate = path.rsplit(".", 1)[-1]
        if candidate not in _REMOVED_COMPANY_OUTSTANDING_ACCOUNT_FIELDS:
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a removed res.company outstanding account field.")
        model = data.get("model") or data.get("resolved_model") or obs_ctx.get("view_model")
        if model is not None and model != "res.company" and f".{candidate}" not in path:
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field reference is not on res.company.")
        if candidate in project_fields.get("res.company", ()):
            return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field is declared on res.company in custom project addons.")
        field_name = candidate
    else:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Unsupported observation kind.")

    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"res.company.{field_name} was removed in Odoo {target_version}; outstanding payment accounts are configured "
            "per journal payment method line (payment_method_line_id.payment_account_id)."
        ),
        target_context={
            "model": "res.company",
            "field": field_name,
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Reference to removed res.company.{field_name} detected.",
                details={"model": "res.company", "field": field_name},
            ),
        ),
    )


PY19_COMPANY_OUTSTANDING_ACCOUNT_FIELDS = RuleDefinition(
    rule_id="PY19-COMPANY-OUTSTANDING-ACCOUNT-001",
    title="res.company.account_journal_payment_debit/credit_account_id removed in Odoo 18+",
    explanation=(
        "Since Odoo 18, 'account_journal_payment_debit_account_id' and 'account_journal_payment_credit_account_id' "
        "were removed from 'res.company'. Accessing them raises AttributeError at runtime."
    ),
    suggestion=(
        "Use 'payment_method_line_id.payment_account_id' or delegate to 'super()._compute_outstanding_account_id()' "
        "according to your accounting workflow."
    ),
    observation_kinds=("ATTRIBUTE_ACCESS", "FIELD_PATH_ACCESS", "XML_FIELD"),
    packs=("17_to_18", "18_to_19", "target_18", "target_19"),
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
    evaluator_id="company_outstanding_account_fields",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_partner_mobile(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match proven res.partner '.mobile' attribute accesses for SAFE_AUTO rename to '.phone'."""
    if observation.kind != "ATTRIBUTE_ACCESS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ATTRIBUTE_ACCESS observation.")
    data = observation.data or {}
    if data.get("attribute") != "mobile" or data.get("resolved_model") != "res.partner":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven res.partner '.mobile' access.")
    project_fields = context.get("project_fields") or {}
    if "mobile" in project_fields.get("res.partner", ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field 'mobile' is declared on res.partner in custom project.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="res.partner.mobile was removed and merged into phone in Odoo 19.",
        target_context={
            "model": "res.partner",
            "old_field": "mobile",
            "target_field": "phone",
            "base": data.get("base"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Attribute '.mobile' accessed on proven 'res.partner' recordset.",
                details={"model": "res.partner", "base": data.get("base"), "attribute": "mobile"},
            ),
        ),
    )


PY19_PARTNER_MOBILE = RuleDefinition(
    rule_id="PY19-PARTNER-MOBILE-001",
    title="res.partner.mobile merged into phone in Odoo 19",
    explanation=(
        "In Odoo 19, the 'mobile' field on 'res.partner' was removed and merged into 'phone'; "
        "accessing '.mobile' on a partner recordset raises AttributeError at runtime."
    ),
    suggestion="Replace '.mobile' with '.phone' on proven res.partner recordsets.",
    observation_kinds=("ATTRIBUTE_ACCESS",),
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
    evaluator_id="partner_mobile",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_move_date_invoice(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match proven account.move '.date_invoice' attribute accesses for SAFE_AUTO rename to '.invoice_date'."""
    if observation.kind != "ATTRIBUTE_ACCESS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ATTRIBUTE_ACCESS observation.")
    data = observation.data or {}
    if data.get("attribute") != "date_invoice" or data.get("resolved_model") != "account.move":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven account.move '.date_invoice' access.")
    project_fields = context.get("project_fields") or {}
    if "date_invoice" in project_fields.get("account.move", ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field 'date_invoice' is declared on account.move in custom project.")
    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"account.move.date_invoice was renamed to invoice_date (invalid in Odoo {target_version}).",
        target_context={
            "model": "account.move",
            "old_field": "date_invoice",
            "target_field": "invoice_date",
            "base": data.get("base"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Attribute '.date_invoice' accessed on proven 'account.move' recordset.",
                details={"model": "account.move", "base": data.get("base"), "attribute": "date_invoice"},
            ),
        ),
    )


PY19_MOVE_DATE_INVOICE = RuleDefinition(
    rule_id="PY19-MOVE-DATE-INVOICE-001",
    title="account.move.date_invoice renamed to invoice_date",
    explanation=(
        "Legacy 'date_invoice' on 'account.move' was renamed to 'invoice_date'; "
        "reading '.date_invoice' raises AttributeError at runtime."
    ),
    suggestion="Replace '.date_invoice' with '.invoice_date' on proven account.move recordsets.",
    observation_kinds=("ATTRIBUTE_ACCESS",),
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
    evaluator_id="move_date_invoice",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _resolve_py_field_comodel(
    model_name: str | None,
    field_name: str,
    context: dict[str, Any],
    target_index: TargetSourceIndex | None,
) -> str | None:
    """Resolve comodel for (model_name, field_name) from project field map or target index."""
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


def _extract_domain_paths(domain_val: Any) -> set[str]:
    """Extract candidate field paths from a Python field domain string or literal list/tuple."""
    paths: set[str] = set()
    if isinstance(domain_val, str):
        if "company_id" not in domain_val:
            return paths
        try:
            expr = ast.parse(domain_val, mode="eval").body
        except SyntaxError:
            return paths
        for sub in ast.walk(expr):
            if isinstance(sub, (ast.Tuple, ast.List)) and len(sub.elts) == 3:
                f_node = sub.elts[0]
                if isinstance(f_node, ast.Constant) and isinstance(f_node.value, str):
                    paths.add(f_node.value)
        return paths

    if isinstance(domain_val, (list, tuple)):
        if len(domain_val) == 3 and isinstance(domain_val[0], str):
            paths.add(domain_val[0])
            return paths
        for elt in domain_val:
            if isinstance(elt, (list, tuple)):
                paths.update(_extract_domain_paths(elt))
    return paths


def _eval_py_account_company_ids(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect Python relational field domains filtering account.account by removed 'company_id' in Odoo 18+."""
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD observation.")
    data = observation.data or {}
    keywords = data.get("keywords") or {}
    domain_val = keywords.get("domain")
    if domain_val is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No static domain keyword on field.")

    candidate_paths = _extract_domain_paths(domain_val)
    if not any(p == "company_id" or p.endswith(".company_id") for p in candidate_paths):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No company_id leaf in field domain.")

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
    model_name = obs_ctx.get("model_name")
    field_name = str(data.get("name") or "")
    comodel = data.get("comodel")
    if not comodel:
        comodel = _resolve_py_field_comodel(model_name, field_name, context, target_index)
    if not comodel:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field comodel could not be proven.")

    matched_paths: set[str] = set()
    for f_path in candidate_paths:
        if f_path == "company_id" and comodel == "account.account":
            matched_paths.add(f_path)
        elif f_path.endswith(".company_id"):
            cur_model: str | None = str(comodel)
            for seg in f_path.split(".")[:-1]:
                cur_model = _resolve_py_field_comodel(cur_model, seg, context, target_index)
                if not cur_model:
                    break
            if cur_model == "account.account":
                matched_paths.add(f_path)

    if not matched_paths:
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="No proven account.account company_id leaf in Python field domain.",
        )

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="In Odoo 18+, account.account.company_id was replaced by company_ids (Many2many); update field domain.",
        target_context={
            "field_name": field_name,
            "comodel": str(comodel),
            "paths": sorted(matched_paths),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Field '{field_name}' domain references removed account.account.company_id.",
                details={"field": field_name, "comodel": str(comodel), "paths": sorted(matched_paths)},
            ),
        ),
    )


PY18_ACCOUNT_COMPANY_IDS = RuleDefinition(
    rule_id="PY18-ACCOUNT-COMPANY-IDS-001",
    title="Python field domain references removed account.account.company_id in Odoo 18+",
    explanation=(
        "In Odoo 18 and 19, account.account.company_id was replaced by the Many2many field company_ids; "
        "Python relational field domains checking ('company_id', ...) on account.account fail view validation with ParseError."
    ),
    suggestion="Replace 'company_id' with 'company_ids' in account.account Python field domains.",
    observation_kinds=("FIELD",),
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
    evaluator_id="py_account_company_ids",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_019_py_account_company_ids/before/models/account_holder.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_019_py_account_company_ids/after/models/account_holder.py",),
)


def _extract_deprecated_domain_paths(domain_val: Any) -> set[str]:
    """Extract field paths with boolean ('deprecated', '='|'!=', True|False) leaves from a domain."""
    paths: set[str] = set()
    if isinstance(domain_val, str):
        if "deprecated" not in domain_val:
            return paths
        try:
            expr = ast.parse(domain_val, mode="eval").body
        except SyntaxError:
            return paths
        for sub in ast.walk(expr):
            if isinstance(sub, (ast.Tuple, ast.List)) and len(sub.elts) == 3:
                f_node, op_node, v_node = sub.elts
                if (
                    isinstance(f_node, ast.Constant)
                    and isinstance(f_node.value, str)
                    and isinstance(op_node, ast.Constant)
                    and op_node.value in {"=", "!="}
                    and isinstance(v_node, ast.Constant)
                    and isinstance(v_node.value, bool)
                ):
                    paths.add(f_node.value)
        return paths

    if isinstance(domain_val, (list, tuple)):
        if (
            len(domain_val) == 3
            and isinstance(domain_val[0], str)
            and domain_val[1] in {"=", "!="}
            and isinstance(domain_val[2], bool)
        ):
            paths.add(domain_val[0])
            return paths
        for elt in domain_val:
            if isinstance(elt, (list, tuple)):
                paths.update(_extract_deprecated_domain_paths(elt))
    return paths


def _eval_py_account_deprecated_domain(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect Python relational field domains filtering account.account by removed 'deprecated' in Odoo 19+."""
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD observation.")
    data = observation.data or {}
    keywords = data.get("keywords") or {}
    domain_val = keywords.get("domain")
    if domain_val is None:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No static domain keyword on field.")

    candidate_paths = _extract_deprecated_domain_paths(domain_val)
    if not any(p == "deprecated" or p.endswith(".deprecated") for p in candidate_paths):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No boolean deprecated leaf in field domain.")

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
    model_name = obs_ctx.get("model_name")
    field_name = str(data.get("name") or "")
    comodel = data.get("comodel")
    if not comodel:
        comodel = _resolve_py_field_comodel(model_name, field_name, context, target_index)
    if not comodel:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field comodel could not be proven.")

    matched_paths: set[str] = set()
    for f_path in candidate_paths:
        if f_path == "deprecated" and comodel == "account.account":
            matched_paths.add(f_path)
        elif f_path.endswith(".deprecated"):
            cur_model: str | None = str(comodel)
            for seg in f_path.split(".")[:-1]:
                cur_model = _resolve_py_field_comodel(cur_model, seg, context, target_index)
                if not cur_model:
                    break
            if cur_model == "account.account":
                matched_paths.add(f_path)

    if not matched_paths:
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="No proven account.account deprecated boolean leaf in Python field domain.",
        )

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="In Odoo 19+, account.account.deprecated was replaced by active (active = not deprecated).",
        target_context={
            "field_name": field_name,
            "comodel": str(comodel),
            "paths": sorted(matched_paths),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Field '{field_name}' domain references removed account.account.deprecated.",
                details={"field": field_name, "comodel": str(comodel), "paths": sorted(matched_paths)},
            ),
        ),
    )


PY19_ACCOUNT_DEPRECATED_DOMAIN = RuleDefinition(
    rule_id="PY19-ACCOUNT-DEPRECATED-DOMAIN-001",
    title="Python field domain references removed account.account.deprecated in Odoo 19+",
    explanation=(
        "In Odoo 19, account.account.deprecated was replaced by the inverted boolean field active; "
        "Python relational field domains checking ('deprecated', '=', False/True) fail view validation with ParseError."
    ),
    suggestion="Replace ('deprecated', '=', False/True) with ('active', '=', True/False) in account.account Python field domains.",
    observation_kinds=("FIELD",),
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
    evaluator_id="py_account_deprecated_domain",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_022_py_account_deprecated_domain/before/models/account_holder.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_022_py_account_deprecated_domain/after/models/account_holder.py",),
)


def _eval_py_fields_date_datetime(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect removed lowercase odoo.fields.date / odoo.fields.datetime attribute accesses in Odoo 18+."""
    if observation.kind != "ATTRIBUTE_ACCESS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ATTRIBUTE_ACCESS observation.")
    data = observation.data or {}
    if data.get("base") != "fields" or data.get("attribute") not in ("date", "datetime"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a fields.date or fields.datetime access.")
    attr = str(data["attribute"])
    replacement = "Date" if attr == "date" else "Datetime"
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"odoo.fields.{attr} was removed in Odoo 18+; use fields.{replacement} instead."
        ),
        target_context={"attribute": attr, "replacement": replacement},
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"AST detected fields.{attr} access.",
                details={"attribute": attr, "replacement": replacement},
            ),
        ),
    )


PY19_FIELDS_DATE_DATETIME = RuleDefinition(
    rule_id="PY19-FIELDS-DATE-DATETIME-001",
    title="Removed odoo.fields.date / fields.datetime access in Odoo 18+",
    explanation=(
        "In Odoo 18 and 19, odoo.fields no longer exports lowercase 'date' or 'datetime' module attributes, "
        "so calls such as fields.date.today() or fields.datetime.now() raise AttributeError at import/runtime."
    ),
    suggestion="Replace fields.date with fields.Date and fields.datetime with fields.Datetime.",
    observation_kinds=("ATTRIBUTE_ACCESS",),
    packs=("common", "17_to_18", "18_to_19", "target_18", "target_19"),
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
    evaluator_id="py_fields_date_datetime",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_025_py_fields_date_datetime/before/models/demo.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_025_py_fields_date_datetime/after/models/demo.py",),
)
