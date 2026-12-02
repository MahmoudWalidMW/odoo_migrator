"""Domain-grouped migration rules and evaluators (py_imports_api)."""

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


PY16_DECORATOR_API_MULTI = RuleDefinition(
    rule_id="PY16-DECO-API-MULTI-001",
    title="Removed @api.multi decorator",
    explanation=(
        "@api.multi was removed in Odoo 13 and is absent in Odoo 17+. "
        "Code using this decorator will raise an AttributeError at runtime."
    ),
    suggestion="Remove the @api.multi decorator. Multi-record behavior is the default.",
    observation_kinds=("FUNCTION", "CALL"),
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
    evaluator_id="api_decorator",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_api_multi.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_api_model.py",
        "tests/fixtures/negative/py_api_multi_comment.py",
    ),
)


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


PY19_ROUTE_TYPE_JSON = RuleDefinition(
    rule_id="PY19-HTTP-ROUTE-JSON-001",
    title="Deprecated @route(type='json') in Odoo 19",
    explanation=(
        "Since Odoo 19, @route(type='json') is a deprecated alias for @route(type='jsonrpc'). "
        "While it still works with a deprecation warning, it should be updated."
    ),
    suggestion="Replace type='json' with type='jsonrpc' in @route() decorators.",
    observation_kinds=("CALL",),
    packs=("18_to_19", "target_19"),
    from_min=14,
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


PY19_OSV_IMPORT = RuleDefinition(
    rule_id="PY19-IMPORT-OSV-001",
    title="Deprecated odoo.osv import in Odoo 19",
    explanation=(
        "Since Odoo 19, odoo.osv is deprecated (emits DeprecationWarning). "
        "Use odoo.fields.Domain instead."
    ),
    suggestion="Replace 'from odoo.osv import ...' with appropriate odoo.fields imports.",
    observation_kinds=("FROM_IMPORT", "IMPORT"),
    packs=("18_to_19", "target_19"),
    from_min=14,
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
        target_version = int(context.get("target_version") or 19)
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"odoo.addons.decimal_precision was removed in Odoo 13+ and does not exist in Odoo {target_version}.",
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


PY19_DECIMAL_PRECISION_IMPORT = RuleDefinition(
    rule_id="PY19-IMPORT-DECIMAL-PRECISION-001",
    title="Removed odoo.addons.decimal_precision import",
    explanation=(
        "decimal_precision was removed as a standalone module in Odoo 13 and is absent in Odoo 17+. "
        "Importing odoo.addons.decimal_precision raises ModuleNotFoundError. "
        "Use digits='Precision Name' directly on Float fields."
    ),
    suggestion="Remove the decimal_precision import and use digits='...' on fields.Float.",
    observation_kinds=("FROM_IMPORT", "IMPORT"),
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
    evaluator_id="decimal_precision_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_decimal_precision_import.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)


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
        target_version = int(context.get("target_version") or 19)
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"'Warning' was removed from odoo.exceptions in Odoo {target_version} (use UserError instead).",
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


PY19_WARNING_EXCEPTION_IMPORT = RuleDefinition(
    rule_id="PY19-IMPORT-WARNING-EXC-001",
    title="Removed Warning exception import from odoo.exceptions",
    explanation=(
        "The 'Warning' exception was removed from odoo.exceptions in Odoo 17+. "
        "Use odoo.exceptions.UserError instead."
    ),
    suggestion="Replace Warning with UserError from odoo.exceptions.",
    observation_kinds=("FROM_IMPORT", "IMPORT"),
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
    evaluator_id="warning_exception_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_warning_exception.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)


def _eval_tools_email_re_import(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match imports of symbols no longer exported from odoo.tools in Odoo 18+ (e.g. email_re)."""
    data = observation.data or {}
    module = data.get("module") or ""
    name = data.get("name") or ""
    target_version = int(context.get("target_version") or 19)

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
            reason=f"'{name}' is no longer exported directly from 'odoo.tools' in Odoo {target_version} (import from 'odoo.tools.mail' instead).",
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
                reason=f"'{attr}' is no longer accessible on '{base}' in Odoo {target_version} (use 'odoo.tools.mail.{attr}' instead).",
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


PY19_TOOLS_EMAIL_RE_IMPORT = RuleDefinition(
    rule_id="PY19-IMPORT-TOOLS-EMAIL-RE-001",
    title="Removed email_re export from odoo.tools in Odoo 18+",
    explanation=(
        "Since Odoo 18, 'email_re' is no longer exported directly from 'odoo.tools' "
        "due to __all__ restrictions in odoo.tools.mail. Importing 'email_re' from 'odoo.tools' "
        "raises 'ImportError: cannot import name email_re from odoo.tools'. "
        "It must be imported from 'odoo.tools.mail' or removed if unused."
    ),
    suggestion="Import 'email_re' from 'odoo.tools.mail' instead or remove the unused import.",
    observation_kinds=("FROM_IMPORT", "ATTRIBUTE_ACCESS"),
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
    evaluator_id="tools_email_re_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_tools_email_re.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)


def _eval_tools_misc_xlsxwriter_import(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect imports of xlsxwriter from odoo.tools.misc / odoo.tools (removed in Odoo 19)."""
    data = observation.data or {}
    module = data.get("module") or ""
    name = data.get("name") or ""
    target_version = int(context.get("target_version") or 19)
    if observation.kind == "FROM_IMPORT" and module in ("odoo.tools.misc", "odoo.tools") and name == "xlsxwriter":
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"'xlsxwriter' is no longer re-exported from '{module}' in Odoo {target_version}; use 'import xlsxwriter'.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"FROM_IMPORT of 'xlsxwriter' from '{module}'.",
                    details={"module": module, "name": name},
                ),
            ),
        )
    if observation.kind == "IMPORT" and module in ("odoo.tools.misc.xlsxwriter", "odoo.tools.xlsxwriter"):
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"'{module}' is not available in Odoo {target_version}; use 'import xlsxwriter'.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"IMPORT of '{module}'.",
                    details={"module": module},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an odoo.tools.misc.xlsxwriter import.")


PY19_TOOLS_MISC_XLSXWRITER_IMPORT = RuleDefinition(
    rule_id="PY19-IMPORT-TOOLS-MISC-XLSXWRITER-001",
    title="Removed xlsxwriter import from odoo.tools.misc in Odoo 19",
    explanation=(
        "In Odoo 19, odoo.tools.misc no longer re-exports xlsxwriter, causing "
        "ImportError: cannot import name 'xlsxwriter' from 'odoo.tools.misc'. "
        "Import xlsxwriter directly instead."
    ),
    suggestion="Replace 'from odoo.tools.misc import xlsxwriter' with 'import xlsxwriter'.",
    observation_kinds=("FROM_IMPORT", "IMPORT"),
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
    evaluator_id="tools_misc_xlsxwriter_import",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_026_py_tools_misc_xlsxwriter/before/models/demo.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_026_py_tools_misc_xlsxwriter/after/models/demo.py",),
)


def _eval_method_clear_caches(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match deprecated/removed BaseModel.clear_caches() calls in Odoo 18+."""
    if observation.kind != "CALL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CALL observation.")

    data = observation.data or {}
    callee = data.get("callee") or ""
    method = data.get("method") or ""
    target_version = int(context.get("target_version") or 19)

    if method == "clear_caches" or (callee and callee.endswith(".clear_caches")):
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"BaseModel.clear_caches() is deprecated/removed in Odoo {target_version}. Use env.registry.clear_cache() instead.",
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason="Call to clear_caches() method.",
                    details={"callee": callee, "method": method},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a clear_caches call.")


PY19_METHOD_CLEAR_CACHES = RuleDefinition(
    rule_id="PY19-METHOD-CLEAR-CACHES-001",
    title="Deprecated/removed BaseModel.clear_caches() in Odoo 18+",
    explanation=(
        "BaseModel.clear_caches() was deprecated in Odoo 18 and removed in Odoo 19. "
        "Calling 'self.clear_caches()' or '<model>.clear_caches()' should be replaced by "
        "'self.env.registry.clear_cache()' (or '<rec>.env.registry.clear_cache()')."
    ),
    suggestion="Replace with 'self.env.registry.clear_cache()'.",
    observation_kinds=("CALL",),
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
    evaluator_id="method_clear_caches",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_clear_caches.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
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
    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Method '{model_name}.{method_name}' has a custom signature different from the Odoo {target_version} target signature.",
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


PY19_METHOD_OVERRIDE_SIGNATURE = RuleDefinition(
    rule_id="PY19-METHOD-OVERRIDE-SIGNATURE-001",
    title="Custom method override signature differs from target Odoo version",
    explanation=(
        "A custom model override has the same method name as a target Odoo method, but its parameters differ. "
        "Odoo method signature drift can cause runtime TypeError or silently incorrect behavior."
    ),
    suggestion="Compare the custom override with the target signature and migrate parameters/callers manually.",
    observation_kinds=("FUNCTION",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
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
    target_version = int(context.get("target_version", 19))
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Known method '{model_name}.{method_name}' is absent from the complete Odoo {target_version} target index.",
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="Complete target index confirms the method is absent.",
            details={"model": model_name, "method": method_name, "remediation": REMOVED_OR_MOVED_METHODS[method_name]},
        ),),
    )


PY19_REMOVED_OR_MOVED_METHOD = RuleDefinition(
    rule_id="PY19-METHOD-REMOVED-OR-MOVED-001",
    title="Known Odoo method was removed or moved in target Odoo version",
    explanation=(
        "A custom override targets a known Odoo method whose absence is proven by the complete target index. "
        "The override may no longer run or may fail during runtime dispatch."
    ),
    suggestion="Review the target method replacement and migrate the override manually; no automatic signature rewrite is attempted.",
    observation_kinds=("FUNCTION",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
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


PY18_ACT_VIEW_MODE_TREE = RuleDefinition(
    rule_id="PY18-ACT-VIEW-MODE-TREE-001",
    title="Legacy 'tree' mode in Python action dictionary view_mode",
    explanation=(
        "Since Odoo 18, 'tree' in action dictionary 'view_mode' values was renamed to 'list'."
    ),
    suggestion="Replace 'tree' mode token with 'list' in the 'view_mode' dictionary entry.",
    observation_kinds=("DICT_VIEW_MODE",),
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
    evaluator_id="py_act_view_mode_tree",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_act_window_tree_mode.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_act_window_list_mode.py",
        "tests/fixtures/negative/py_api_model.py",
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
    evaluator_id="py_ir_sequence_get",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_008_batch_create/before/models/sale_order.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_008_batch_create/after/models/sale_order.py",),
)


def _eval_users_groups_id(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match proven res.users 'groups_id' attribute accesses and ormcache key expressions for SAFE_AUTO rename to 'group_ids'."""
    if observation.kind not in ("ATTRIBUTE_ACCESS", "ORMCACHE_EXPR"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ATTRIBUTE_ACCESS or ORMCACHE_EXPR observation.")
    data = observation.data or {}
    if data.get("attribute") != "groups_id" or data.get("resolved_model") != "res.users":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven res.users 'groups_id' access.")
    project_fields = context.get("project_fields") or {}
    if "groups_id" in project_fields.get("res.users", ()):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Field 'groups_id' is declared in custom project.")
    target_ctx: dict[str, Any] = {
        "model": "res.users",
        "old_field": "groups_id",
        "target_field": "group_ids",
        "base": data.get("base"),
        "observation_kind": observation.kind,
    }
    if observation.kind == "ORMCACHE_EXPR":
        target_ctx["expression"] = data.get("expression")
        target_ctx["decorator"] = data.get("decorator")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="res.users.groups_id was renamed to group_ids in Odoo 19.",
        target_context=target_ctx,
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Attribute 'groups_id' referenced on proven 'res.users' recordset.",
                details={"model": "res.users", "base": data.get("base"), "attribute": "groups_id", "kind": observation.kind},
            ),
        ),
    )


PY19_USERS_GROUPS_ID = RuleDefinition(
    rule_id="PY19-USERS-GROUPS-ID-001",
    title="res.users.groups_id renamed to group_ids in Odoo 19",
    explanation=(
        "In Odoo 19, the 'groups_id' field on 'res.users' was renamed to 'group_ids'; accessing '.groups_id' "
        "in Python code or @tools.ormcache(...) key expressions raises AttributeError at runtime."
    ),
    suggestion="Replace '.groups_id' with '.group_ids' on proven res.users recordsets.",
    observation_kinds=("ATTRIBUTE_ACCESS", "ORMCACHE_EXPR"),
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
    evaluator_id="users_groups_id",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_user_has_groups(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match calls to removed BaseModel.user_has_groups(...) inside Odoo model classes."""
    if observation.kind != "CALL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CALL observation.")
    obs_context = observation.context or {}
    if not obs_context.get("model_name"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not inside an Odoo model class.")
    data = observation.data or {}
    if data.get("method") != "user_has_groups":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a user_has_groups() call.")
    callee = str(data.get("callee") or "")
    if callee.startswith("super.") or callee == "user_has_groups":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a recordset .user_has_groups() call.")
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"BaseModel.user_has_groups() was removed in Odoo {target_version} in favor of env.user.has_group() / env.user.has_groups().",
        target_context={
            "model": obs_context.get("model_name"),
            "callee": callee,
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Call to removed BaseModel.user_has_groups() detected.",
                details={"callee": callee, "model": obs_context.get("model_name")},
            ),
        ),
    )


PY19_USER_HAS_GROUPS = RuleDefinition(
    rule_id="PY19-USER-HAS-GROUPS-001",
    title="BaseModel.user_has_groups() removed in Odoo 18+",
    explanation=(
        "Since Odoo 18, BaseModel.user_has_groups() was removed. Use self.env.user.has_group(...) for a single "
        "group XML ID or self.env.user.has_groups(...) for comma-separated or negated group expressions."
    ),
    suggestion="Replace '<rec>.user_has_groups(...)' with '<rec>.env.user.has_group(...)' (or 'has_groups(...)').",
    observation_kinds=("CALL",),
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
    evaluator_id="user_has_groups",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_env_context_assign(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match assignments to '*.env.context' or 'env.context' (read-only Environment attribute)."""
    if observation.kind != "ENV_CONTEXT_ASSIGN":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ENV_CONTEXT_ASSIGN observation.")
    data = observation.data or {}
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Environment.context is read-only in Odoo {target_version}; direct assignment raises AttributeError.",
        target_context={
            "base": data.get("base", ""),
            "is_env_var": bool(data.get("is_env_var")),
            "target_count": data.get("target_count", 1),
            "in_model_class": bool(data.get("in_model_class")),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Direct assignment to '.env.context' or 'env.context' detected.",
                details={
                    "base": data.get("base", ""),
                    "in_model_class": bool(data.get("in_model_class")),
                },
            ),
        ),
    )


PY19_ENV_CONTEXT_ASSIGN = RuleDefinition(
    rule_id="PY19-ENV-CONTEXT-ASSIGN-001",
    title="Environment.context is read-only (use with_context() or env())",
    explanation=(
        "Odoo Environment attributes including 'context' are read-only; assigning to "
        "'self.env.context = ...' or 'env.context = ...' raises AttributeError at runtime."
    ),
    suggestion=(
        "Replace 'self.env.context = ...' with 'self = self.with_context(...)' or "
        "'self = self.with_env(self.env(context=...))'."
    ),
    observation_kinds=("ENV_CONTEXT_ASSIGN",),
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
    evaluator_id="env_context_assign",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_self_context(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match deprecated '._context' recordset attribute reads for SAFE_AUTO rewrite to '.env.context'."""
    if observation.kind != "ATTRIBUTE_ACCESS":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ATTRIBUTE_ACCESS observation.")
    data = observation.data or {}
    if data.get("attribute") != "_context":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a '._context' access.")
    obs_ctx = observation.context or {}
    if not (obs_ctx.get("model_name") or data.get("resolved_model")):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Receiver is not a proven Odoo model/recordset.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="Record._context is deprecated in Odoo 19; use .env.context directly.",
        target_context={
            "base": data.get("base"),
            "model": data.get("resolved_model") or obs_ctx.get("model_name"),
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Access to deprecated '._context' detected on Odoo recordset.",
                details={"base": data.get("base"), "attribute": "_context"},
            ),
        ),
    )


PY19_SELF_CONTEXT = RuleDefinition(
    rule_id="PY19-SELF-CONTEXT-001",
    title="Deprecated Record._context attribute in Odoo 19 (use .env.context)",
    explanation=(
        "In Odoo 19, accessing 'self._context' (or 'record._context') emits DeprecationWarning: "
        "Deprecated since 19.0, use self.env.context directly."
    ),
    suggestion="Replace '._context' with '.env.context'.",
    observation_kinds=("ATTRIBUTE_ACCESS",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.DEPRECATION,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.SAFE_AUTO,
    fix_risk=FixRisk.MECHANICAL,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="self_context",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)
