"""Typed rule evaluation outcomes, evidence resolutions, and deterministic evaluator bindings."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Callable, Protocol

from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import IndexCoverage, InheritanceCertainty


class EvidenceState(StrEnum):
    SATISFIED = "satisfied"
    UNSATISFIED = "unsatisfied"
    UNKNOWN = "unknown"


class EvaluationState(StrEnum):
    MATCH = "match"
    NO_MATCH = "no_match"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    REVIEW = "review"


@dataclass(frozen=True)
class EvidenceResolution:
    state: EvidenceState
    requirement: str
    reason: str
    details: dict[str, Any] = field(default_factory=dict)
    target_context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RuleEvaluationResult:
    state: EvaluationState
    reason: str
    evidence: tuple[EvidenceResolution, ...] = ()
    target_context: dict[str, Any] = field(default_factory=dict)
    items: tuple[dict[str, Any], ...] = ()


class RuleEvaluator(Protocol):
    def __call__(
        self,
        rule: Any,
        observation: Any,
        target_index: TargetSourceIndex | None,
        context: dict[str, Any],
    ) -> RuleEvaluationResult:
        ...


# --- Identity Extraction Helpers ---

def extract_model_identity(
    observation: Any,
    context: dict[str, Any],
) -> tuple[str | None, bool, str]:
    """
    Extract model identity with deterministic precedence:
    1. Evaluator context ('model', 'model_name')
    2. Observation data ('model', 'model_name')
    3. Observation context ('model_name', 'model', 'view_model')

    Returns: (model_name, is_ambiguous, reason)
    If observation context marks model_certainty == 'unknown' or conflicting values exist,
    returns (None, True, reason).
    """
    eval_model = context.get("model") or context.get("model_name")
    if eval_model:
        return str(eval_model), False, ""

    data = getattr(observation, "data", {}) or {}
    obs_ctx = getattr(observation, "context", {}) or {}

    if obs_ctx.get("model_certainty") == "unknown":
        return None, True, "Model certainty in observation context is unknown."

    data_model = data.get("model") or data.get("model_name")
    ctx_model = (
        obs_ctx.get("model_name")
        or obs_ctx.get("model")
        or obs_ctx.get("view_model")
        or (obs_ctx.get("record_model") if obs_ctx.get("record_model") != "ir.ui.view" else None)
    )

    if data_model and ctx_model and data_model != ctx_model:
        return None, True, f"Conflict between observation data model '{data_model}' and context model '{ctx_model}'."

    chosen = data_model or ctx_model
    if chosen:
        return str(chosen), False, ""

    return None, False, "Observation lacks model name specification."


def extract_field_identity(
    observation: Any,
    context: dict[str, Any],
) -> tuple[str | None, bool, str]:
    """
    Extract field identity with deterministic precedence:
    1. Evaluator context ('field', 'field_name')
    2. Observation data ('field', 'field_name', or 'name' for field-like observations)
    3. Observation context ('field', 'field_name')

    Returns: (field_name, is_ambiguous, reason)
    """
    eval_field = context.get("field") or context.get("field_name")
    if eval_field:
        return str(eval_field), False, ""

    data = getattr(observation, "data", {}) or {}
    obs_ctx = getattr(observation, "context", {}) or {}

    data_field = data.get("field") or data.get("field_name")
    if not data_field:
        kind = getattr(observation, "kind", "")
        if kind in ("FIELD", "XML_FIELD"):
            data_field = data.get("name")

    ctx_field = obs_ctx.get("field") or obs_ctx.get("field_name")

    if data_field and ctx_field and data_field != ctx_field:
        return None, True, f"Conflict between data field '{data_field}' and context field '{ctx_field}'."

    chosen = data_field or ctx_field
    if chosen:
        return str(chosen), False, ""

    return None, False, "Observation lacks field name specification."


def extract_method_identity(
    observation: Any,
    context: dict[str, Any],
) -> tuple[str | None, bool, str]:
    """
    Extract method identity with deterministic precedence:
    1. Evaluator context ('method', 'method_name')
    2. Observation data ('method', 'method_name', or 'name'/'callee' for function/call observations)
    3. Observation context ('method', 'method_name')

    Returns: (method_name, is_ambiguous, reason)
    """
    eval_method = context.get("method") or context.get("method_name")
    if eval_method:
        return str(eval_method), False, ""

    data = getattr(observation, "data", {}) or {}
    obs_ctx = getattr(observation, "context", {}) or {}

    data_method = data.get("method") or data.get("method_name")
    if not data_method:
        kind = getattr(observation, "kind", "")
        if kind in ("FUNCTION", "METHOD"):
            data_method = data.get("name")
        elif kind == "CALL":
            data_method = data.get("callee")

    ctx_method = obs_ctx.get("method") or obs_ctx.get("method_name")

    if data_method and ctx_method and data_method != ctx_method:
        return None, True, f"Conflict between data method '{data_method}' and context method '{ctx_method}'."

    chosen = data_method or ctx_method
    if chosen:
        return str(chosen), False, ""

    return None, False, "Observation lacks method name specification."


def extract_xmlid_identity(
    observation: Any,
    context: dict[str, Any],
) -> tuple[str | None, bool, str]:
    """
    Extract target XMLID identity with deterministic precedence:
    1. Evaluator context ('xmlid', 'target_xmlid')
    2. Observation data ('xmlid', 'target_xmlid', or 'id' for record-like observations)
    3. Observation context ('xmlid', 'target_xmlid', 'view_xmlid')

    Returns: (xmlid, is_ambiguous, reason)
    """
    eval_xmlid = context.get("xmlid") or context.get("target_xmlid")
    if eval_xmlid:
        return str(eval_xmlid), False, ""

    data = getattr(observation, "data", {}) or {}
    obs_ctx = getattr(observation, "context", {}) or {}

    data_xmlid = data.get("xmlid") or data.get("target_xmlid")
    if not data_xmlid:
        kind = getattr(observation, "kind", "")
        if kind in ("XML_RECORD", "QWEB_TEMPLATE"):
            data_xmlid = data.get("id")

    ctx_xmlid = obs_ctx.get("xmlid") or obs_ctx.get("target_xmlid") or obs_ctx.get("view_xmlid")

    if data_xmlid and ctx_xmlid:
        mod = getattr(observation, "module", "")
        is_same = (
            data_xmlid == ctx_xmlid
            or (mod and ctx_xmlid == f"{mod}.{data_xmlid}")
            or (mod and data_xmlid == f"{mod}.{ctx_xmlid}")
        )
        if not is_same:
            return None, True, f"Conflict between data XMLID '{data_xmlid}' and context XMLID '{ctx_xmlid}'."

    chosen = data_xmlid or ctx_xmlid
    if chosen:
        return str(chosen), False, ""

    return None, False, "Observation lacks XMLID specification."


def extract_parent_xmlid_identity(
    observation: Any,
    context: dict[str, Any],
) -> tuple[str | None, bool, str]:
    """
    Extract parent view XMLID with deterministic precedence:
    1. Evaluator context ('parent_xmlid', 'inherit_id')
    2. Observation data ('inherit_id', 'parent_xmlid', 'xmlid')
    3. Observation context ('parent_xmlid', 'inherit_id')

    Returns: (parent_xmlid, is_ambiguous, reason)
    """
    eval_parent = context.get("parent_xmlid") or context.get("inherit_id")
    if eval_parent:
        return str(eval_parent), False, ""

    data = getattr(observation, "data", {}) or {}
    obs_ctx = getattr(observation, "context", {}) or {}

    data_parent = data.get("inherit_id") or data.get("parent_xmlid")
    if not data_parent and getattr(observation, "kind", "") in ("VIEW_INHERIT_ID", "XPATH"):
        data_parent = data.get("xmlid")

    ctx_parent = obs_ctx.get("parent_xmlid") or obs_ctx.get("inherit_id")

    if data_parent and ctx_parent and data_parent != ctx_parent:
        return None, True, f"Conflict between data parent XMLID '{data_parent}' and context parent XMLID '{ctx_parent}'."

    chosen = data_parent or ctx_parent
    if chosen:
        return str(chosen), False, ""

    return None, False, "Parent view XMLID missing in observation data."


def extract_module_identity(
    observation: Any,
    context: dict[str, Any],
) -> tuple[str | None, bool, str]:
    """
    Extract module dependency identity with deterministic precedence:
    1. Evaluator context ('module', 'module_name', 'dependency')
    2. Observation data ('dependency', 'module', 'name')
    3. Observation context ('module')

    Returns: (module_name, is_ambiguous, reason)
    """
    eval_mod = context.get("module") or context.get("module_name") or context.get("dependency")
    if eval_mod:
        return str(eval_mod), False, ""

    data = getattr(observation, "data", {}) or {}
    obs_ctx = getattr(observation, "context", {}) or {}

    data_mod = data.get("dependency") or data.get("module") or data.get("name")
    ctx_mod = obs_ctx.get("module")

    if data_mod and ctx_mod and data_mod != ctx_mod and getattr(observation, "kind", "") != "MANIFEST_DEPENDS":
        return None, True, f"Conflict between data module '{data_mod}' and context module '{ctx_mod}'."

    chosen = data_mod or ctx_mod
    if chosen:
        return str(chosen), False, ""

    return None, False, "Module dependency missing in observation data."



# --- Evidence Resolvers using TargetSourceIndex ---

def resolve_source_observation(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    if observation.kind in rule.observation_kinds:
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="source_observation",
            reason=f"Observation kind '{observation.kind}' matched rule observation kinds.",
            details={"kind": observation.kind},
        )
    return EvidenceResolution(
        state=EvidenceState.UNSATISFIED,
        requirement="source_observation",
        reason=f"Observation kind '{observation.kind}' not in {rule.observation_kinds}.",
    )


def resolve_target_model_present(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    model_name, is_ambiguous, reason = extract_model_identity(observation, context)
    if is_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_model_present",
            reason=reason,
            details={"ambiguous": True},
        )
    if not model_name:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_model_present",
            reason=reason or "Observation lacks model name specification.",
        )
    project_models = context.get("project_models") or ()
    if model_name in project_models:
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="target_model_present",
            reason=f"Model '{model_name}' is defined in custom project addons.",
            target_context={"model": model_name, "origin": "custom_project"},
        )
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_model_present",
            reason="Target source index unavailable.",
        )
    if target_index.has_model(model_name):
        providers = target_index.model_providers(model_name)
        target_ctx = {
            "model": model_name,
            "classes": [p.class_name for p in providers],
            "providers": [p.location.to_dict() for p in providers],
        }
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="target_model_present",
            reason=f"Model '{model_name}' is present in target index.",
            target_context=target_ctx,
        )
    return EvidenceResolution(
        state=EvidenceState.UNSATISFIED,
        requirement="target_model_present",
        reason=f"Model '{model_name}' is absent from target index.",
    )


def resolve_target_model_absent_certain(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    model_name, is_ambiguous, reason = extract_model_identity(observation, context)
    if is_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_model_absent_certain",
            reason=reason,
            details={"ambiguous": True},
        )
    if not model_name:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_model_absent_certain",
            reason=reason or "Observation lacks model name specification.",
        )
    project_models = context.get("project_models") or ()
    if model_name in project_models:
        return EvidenceResolution(
            state=EvidenceState.UNSATISFIED,
            requirement="target_model_absent_certain",
            reason=f"Model '{model_name}' is defined in custom project addons.",
        )
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_model_absent_certain",
            reason="Target source index unavailable; model absence cannot be confirmed.",
        )
    if target_index.has_model(model_name):
        return EvidenceResolution(
            state=EvidenceState.UNSATISFIED,
            requirement="target_model_absent_certain",
            reason=f"Model '{model_name}' is present in target index.",
        )
    coverage = target_index.check_model_coverage()
    if coverage is not IndexCoverage.COMPLETE_FOR_QUERY:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_model_absent_certain",
            reason=f"Target index coverage is {coverage.value}; model absence cannot be confirmed.",
            details={"coverage": coverage.value},
        )
    return EvidenceResolution(
        state=EvidenceState.SATISFIED,
        requirement="target_model_absent_certain",
        reason=f"Model '{model_name}' is confirmed absent from complete target index.",
        target_context={"model": model_name, "absent": True},
    )


def resolve_target_field_present(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_present",
            reason="Target source index unavailable.",
        )
    model_name, is_model_ambiguous, model_reason = extract_model_identity(observation, context)
    if is_model_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_present",
            reason=model_reason,
            details={"ambiguous": True},
        )
    field_name, is_field_ambiguous, field_reason = extract_field_identity(observation, context)
    if is_field_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_present",
            reason=field_reason,
            details={"ambiguous": True},
        )
    if not model_name or not field_name:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_present",
            reason="Model or field name missing in observation data.",
        )
    exists, certainty, defs = target_index.model_has_field(model_name, field_name)
    if exists:
        target_ctx = {
            "model": model_name,
            "field": field_name,
            "certainty": str(certainty.value),
            "definitions": [d.to_dict() for d in defs],
        }
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="target_field_present",
            reason=f"Field '{field_name}' exists on '{model_name}' ({certainty.value}).",
            details={"certainty": str(certainty.value)},
            target_context=target_ctx,
        )
    if certainty is InheritanceCertainty.UNKNOWN:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_present",
            reason=f"Field '{field_name}' on '{model_name}' cannot be resolved due to incomplete inheritance.",
            details={"certainty": "unknown"},
        )
    return EvidenceResolution(
        state=EvidenceState.UNSATISFIED,
        requirement="target_field_present",
        reason=f"Field '{field_name}' is absent from '{model_name}'.",
        details={"certainty": str(certainty.value)},
    )


def resolve_target_field_absent_certain(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_absent_certain",
            reason="Target source index unavailable; field absence cannot be confirmed.",
        )
    model_name, is_model_ambiguous, model_reason = extract_model_identity(observation, context)
    if is_model_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_absent_certain",
            reason=model_reason,
            details={"ambiguous": True},
        )
    field_name, is_field_ambiguous, field_reason = extract_field_identity(observation, context)
    if is_field_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_absent_certain",
            reason=field_reason,
            details={"ambiguous": True},
        )
    if not model_name or not field_name:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_absent_certain",
            reason="Model or field name missing in observation data.",
        )
    exists, certainty, defs = target_index.model_has_field(model_name, field_name)
    if exists:
        return EvidenceResolution(
            state=EvidenceState.UNSATISFIED,
            requirement="target_field_absent_certain",
            reason=f"Field '{field_name}' is present on model '{model_name}'.",
        )
    # CRITICAL: UNKNOWN != ABSENT. Unresolved inheritance must never become confirmed absence.
    if certainty is InheritanceCertainty.UNKNOWN:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_field_absent_certain",
            reason=(
                f"Field '{field_name}' on '{model_name}' absence cannot be confirmed "
                "because inheritance could not be statically resolved."
            ),
            details={"certainty": "unknown"},
        )
    target_ctx = {
        "model": model_name,
        "field": field_name,
        "absent": True,
        "certainty": str(certainty.value),
    }
    return EvidenceResolution(
        state=EvidenceState.SATISFIED,
        requirement="target_field_absent_certain",
        reason=f"Field '{field_name}' on '{model_name}' is confirmed absent across all statically resolved ancestor models.",
        details={"certainty": str(certainty.value)},
        target_context=target_ctx,
    )


def resolve_target_method_present(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_present",
            reason="Target source index unavailable.",
        )
    model_name, is_model_ambiguous, model_reason = extract_model_identity(observation, context)
    if is_model_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_present",
            reason=model_reason,
            details={"ambiguous": True},
        )
    method_name, is_method_ambiguous, method_reason = extract_method_identity(observation, context)
    if is_method_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_present",
            reason=method_reason,
            details={"ambiguous": True},
        )
    if not model_name or not method_name:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_present",
            reason="Model or method name missing in observation data.",
        )
    exists, certainty, defs = target_index.model_has_method(model_name, method_name)
    if exists:
        target_ctx = {
            "model": model_name,
            "method": method_name,
            "certainty": str(certainty.value),
            "signatures": target_index.method_signatures(model_name, method_name),
        }
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="target_method_present",
            reason=f"Method '{method_name}' exists on '{model_name}' ({certainty.value}).",
            details={"certainty": str(certainty.value)},
            target_context=target_ctx,
        )
    if certainty is InheritanceCertainty.UNKNOWN:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_present",
            reason=f"Method '{method_name}' on '{model_name}' cannot be resolved due to incomplete inheritance.",
            details={"certainty": "unknown"},
        )
    return EvidenceResolution(
        state=EvidenceState.UNSATISFIED,
        requirement="target_method_present",
        reason=f"Method '{method_name}' is absent from '{model_name}'.",
        details={"certainty": str(certainty.value)},
    )


def resolve_target_method_absent_certain(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_absent_certain",
            reason="Target source index unavailable; method absence cannot be confirmed.",
        )
    model_name, is_model_ambiguous, model_reason = extract_model_identity(observation, context)
    if is_model_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_absent_certain",
            reason=model_reason,
            details={"ambiguous": True},
        )
    method_name, is_method_ambiguous, method_reason = extract_method_identity(observation, context)
    if is_method_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_absent_certain",
            reason=method_reason,
            details={"ambiguous": True},
        )
    if not model_name or not method_name:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_absent_certain",
            reason="Model or method name missing in observation data.",
        )
    exists, certainty, defs = target_index.model_has_method(model_name, method_name)
    if exists:
        return EvidenceResolution(
            state=EvidenceState.UNSATISFIED,
            requirement="target_method_absent_certain",
            reason=f"Method '{method_name}' is present on model '{model_name}'.",
        )
    # CRITICAL: UNKNOWN != ABSENT. Unresolved inheritance must never become confirmed absence.
    if certainty is InheritanceCertainty.UNKNOWN:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_method_absent_certain",
            reason=(
                f"Method '{method_name}' on '{model_name}' absence cannot be confirmed "
                "because inheritance could not be statically resolved."
            ),
            details={"certainty": "unknown"},
        )
    target_ctx = {
        "model": model_name,
        "method": method_name,
        "absent": True,
        "certainty": str(certainty.value),
    }
    return EvidenceResolution(
        state=EvidenceState.SATISFIED,
        requirement="target_method_absent_certain",
        reason=f"Method '{method_name}' on '{model_name}' is confirmed absent across all statically resolved ancestor models.",
        details={"certainty": str(certainty.value)},
        target_context=target_ctx,
    )


def resolve_target_xmlid_present(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    xmlid, is_ambiguous, reason = extract_xmlid_identity(observation, context)
    if is_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_xmlid_present",
            reason=reason,
            details={"ambiguous": True},
        )
    if not xmlid:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_xmlid_present",
            reason=reason or "XMLID missing in observation data.",
        )
    project_xmlids = context.get("project_xmlids") or ()
    obs_mod = getattr(observation, "module", "")
    if xmlid in project_xmlids or ("." not in xmlid and obs_mod and f"{obs_mod}.{xmlid}" in project_xmlids):
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="target_xmlid_present",
            reason=f"Target XMLID '{xmlid}' exists in custom project addons.",
            target_context={"xmlid": xmlid, "origin": "custom_project"},
        )
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_xmlid_present",
            reason="Target source index unavailable.",
        )
    if target_index.has_xmlid(xmlid):
        xml_info = target_index.get_xmlid(xmlid)
        target_ctx = {
            "xmlid": xmlid,
            "module": xml_info.module if xml_info else "",
            "model": xml_info.model if xml_info else "",
            "location": xml_info.location.to_dict() if xml_info else {},
        }
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="target_xmlid_present",
            reason=f"Target XMLID '{xmlid}' exists in target index.",
            target_context=target_ctx,
        )
    return EvidenceResolution(
        state=EvidenceState.UNSATISFIED,
        requirement="target_xmlid_present",
        reason=f"Target XMLID '{xmlid}' is not found in target index.",
    )


def resolve_target_xmlid_absent_certain(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    xmlid, is_ambiguous, reason = extract_xmlid_identity(observation, context)
    if is_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_xmlid_absent_certain",
            reason=reason,
            details={"ambiguous": True},
        )
    if not xmlid:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_xmlid_absent_certain",
            reason=reason or "XMLID missing in observation data.",
        )
    project_xmlids = context.get("project_xmlids") or ()
    obs_mod = getattr(observation, "module", "")
    if xmlid in project_xmlids or ("." not in xmlid and obs_mod and f"{obs_mod}.{xmlid}" in project_xmlids):
        return EvidenceResolution(
            state=EvidenceState.UNSATISFIED,
            requirement="target_xmlid_absent_certain",
            reason=f"Target XMLID '{xmlid}' is present in custom project addons.",
        )
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_xmlid_absent_certain",
            reason="Target source index unavailable; XMLID absence cannot be confirmed.",
        )
    if target_index.has_xmlid(xmlid):
        return EvidenceResolution(
            state=EvidenceState.UNSATISFIED,
            requirement="target_xmlid_absent_certain",
            reason=f"Target XMLID '{xmlid}' is present in target index.",
        )
    if "." in xmlid:
        module_name = xmlid.split(".", 1)[0]
        discovered_modules = context.get("discovered_modules") or ()
        if module_name in discovered_modules:
            return EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement="target_xmlid_absent_certain",
                reason=f"XMLID '{xmlid}' is confirmed absent from custom module '{module_name}'.",
                target_context={"xmlid": xmlid, "module": module_name, "absent": True},
            )
        if not target_index.has_module(module_name):
            mod_cov = target_index.check_module_coverage()
            if mod_cov is IndexCoverage.COMPLETE_FOR_QUERY:
                return EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement="target_xmlid_absent_certain",
                    reason=f"Module '{module_name}' is confirmed absent from complete target index.",
                    target_context={"xmlid": xmlid, "module": module_name, "absent": True},
                )
        coverage = target_index.check_module_xml_coverage(module_name)
        if coverage is not IndexCoverage.COMPLETE_FOR_QUERY:
            return EvidenceResolution(
                state=EvidenceState.UNKNOWN,
                requirement="target_xmlid_absent_certain",
                reason=(
                    f"Module '{module_name}' XML coverage is {coverage.value}; "
                    "XMLID absence cannot be confirmed."
                ),
                details={"coverage": coverage.value, "module": module_name},
            )
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="target_xmlid_absent_certain",
            reason=f"XMLID '{xmlid}' is confirmed absent from target module '{module_name}'.",
            target_context={"xmlid": xmlid, "module": module_name, "absent": True},
        )
    return EvidenceResolution(
        state=EvidenceState.UNKNOWN,
        requirement="target_xmlid_absent_certain",
        reason=f"XMLID '{xmlid}' is unqualified; absence cannot be confirmed without owning module.",
    )


def resolve_direct_parent_view_available(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    parent_xmlid, is_ambiguous, reason = extract_parent_xmlid_identity(observation, context)
    if is_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="direct_parent_view_available",
            reason=reason,
            details={"ambiguous": True},
        )
    if not parent_xmlid:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="direct_parent_view_available",
            reason=reason or "Parent view XMLID missing in observation data.",
        )
    project_views = context.get("project_views") or {}
    obs_mod = getattr(observation, "module", "")
    custom_view = project_views.get(parent_xmlid) or (
        project_views.get(f"{obs_mod}.{parent_xmlid}") if "." not in parent_xmlid and obs_mod else None
    )
    if custom_view is not None:
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="direct_parent_view_available",
            reason=f"Direct parent view '{parent_xmlid}' resolved in custom project addons.",
            target_context={
                "parent_xmlid": parent_xmlid,
                "parent_model": custom_view.get("model", ""),
                "parent_arch": custom_view.get("arch", ""),
                "origin": "custom_project",
            },
        )
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="direct_parent_view_available",
            reason="Target source index unavailable.",
        )
    view_info = target_index.get_view(parent_xmlid)
    if view_info is not None:
        target_ctx = {
            "parent_xmlid": parent_xmlid,
            "parent_model": view_info.model,
            "parent_arch": view_info.arch,
            "location": view_info.location.to_dict() if view_info.location else {},
        }
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="direct_parent_view_available",
            reason=f"Direct parent view '{parent_xmlid}' resolved in target index.",
            target_context=target_ctx,
        )
    if "." in parent_xmlid:
        module_name = parent_xmlid.split(".", 1)[0]
        if not target_index.has_module(module_name):
            mod_cov = target_index.check_module_coverage()
            if mod_cov is IndexCoverage.COMPLETE_FOR_QUERY:
                return EvidenceResolution(
                    state=EvidenceState.UNSATISFIED,
                    requirement="direct_parent_view_available",
                    reason=f"Module '{module_name}' is confirmed absent from complete target index.",
                    details={"module": module_name},
                )
        coverage = target_index.check_module_xml_coverage(module_name)
        if coverage is IndexCoverage.COMPLETE_FOR_QUERY:
            return EvidenceResolution(
                state=EvidenceState.UNSATISFIED,
                requirement="direct_parent_view_available",
                reason=f"Direct parent view '{parent_xmlid}' is confirmed absent from module '{module_name}'.",
                details={"coverage": coverage.value, "module": module_name},
            )
    return EvidenceResolution(
        state=EvidenceState.UNKNOWN,
        requirement="direct_parent_view_available",
        reason=f"Direct parent view '{parent_xmlid}' could not be resolved in target index.",
    )


def resolve_target_module_present(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    mod, is_ambiguous, reason = extract_module_identity(observation, context)
    if is_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_module_present",
            reason=reason,
            details={"ambiguous": True},
        )
    if not mod:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_module_present",
            reason=reason or "Module identity missing in observation data.",
        )
    discovered_modules = context.get("discovered_modules") or ()
    if mod in discovered_modules:
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="target_module_present",
            reason=f"Target module '{mod}' exists in custom project addons.",
            target_context={"module": mod, "origin": "custom_project"},
        )
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_module_present",
            reason="Target source index unavailable; module presence cannot be verified.",
        )
    if target_index.has_module(mod):
        mod_info = target_index.get_module(mod)
        return EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement="target_module_present",
            reason=f"Target module '{mod}' exists in target index.",
            target_context={"module": mod, "origin": mod_info.origin.value if mod_info else ""},
        )
    return EvidenceResolution(
        state=EvidenceState.UNSATISFIED,
        requirement="target_module_present",
        reason=f"Target module '{mod}' is not found in target index.",
    )


def resolve_target_module_absent_certain(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> EvidenceResolution:
    mod, is_ambiguous, reason = extract_module_identity(observation, context)
    if is_ambiguous:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_module_absent_certain",
            reason=reason,
            details={"ambiguous": True},
        )
    if not mod:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_module_absent_certain",
            reason=reason or "Module identity missing in observation data.",
        )
    discovered_modules = context.get("discovered_modules") or ()
    if mod in discovered_modules:
        return EvidenceResolution(
            state=EvidenceState.UNSATISFIED,
            requirement="target_module_absent_certain",
            reason=f"Target module '{mod}' is present in custom project addons.",
        )
    if target_index is None:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_module_absent_certain",
            reason="Target source index unavailable; module absence cannot be confirmed.",
        )
    if target_index.has_module(mod):
        return EvidenceResolution(
            state=EvidenceState.UNSATISFIED,
            requirement="target_module_absent_certain",
            reason=f"Target module '{mod}' is present in target index.",
        )

    # In accordance with DEC-007, global absence claims require proven completeness
    coverage = target_index.check_module_coverage()
    if coverage is not IndexCoverage.COMPLETE_FOR_QUERY:
        return EvidenceResolution(
            state=EvidenceState.UNKNOWN,
            requirement="target_module_absent_certain",
            reason=f"Target index coverage is {coverage.value}; module absence cannot be confirmed.",
            details={"coverage": coverage.value, "module": mod},
        )

    return EvidenceResolution(
        state=EvidenceState.SATISFIED,
        requirement="target_module_absent_certain",
        reason=f"Target module '{mod}' is confirmed absent from complete target index.",
        details={"coverage": coverage.value, "module": mod},
    )


EVIDENCE_RESOLVER_REGISTRY: dict[str, Callable] = {
    "source_observation": resolve_source_observation,
    "target_model_present": resolve_target_model_present,
    "target_model_absent_certain": resolve_target_model_absent_certain,
    "target_module_present": resolve_target_module_present,
    "target_module_absent_certain": resolve_target_module_absent_certain,
    "target_field_present": resolve_target_field_present,
    "target_field_absent_certain": resolve_target_field_absent_certain,
    "target_method_present": resolve_target_method_present,
    "target_method_absent_certain": resolve_target_method_absent_certain,
    "target_xmlid_present": resolve_target_xmlid_present,
    "target_xmlid_absent_certain": resolve_target_xmlid_absent_certain,
    "direct_parent_view_available": resolve_direct_parent_view_available,
}


# --- Evaluators ---

def source_observation_evaluator(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Evaluator for rules requiring only structural source observation match."""
    res = resolve_source_observation(rule, observation, target_index, context)
    if res.state is EvidenceState.SATISFIED:
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason="Source observation matches structural rule contract.",
            evidence=(res,),
        )
    return RuleEvaluationResult(
        state=EvaluationState.NO_MATCH,
        reason=res.reason,
        evidence=(res,),
    )


def target_backed_evaluator(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Evaluator for rules requiring target index evidence verification."""
    resolutions: list[EvidenceResolution] = []
    accumulated_context: dict[str, Any] = {}

    for req in rule.evidence_requirements:
        req_str = req.value if hasattr(req, "value") else str(req)
        resolver = EVIDENCE_RESOLVER_REGISTRY.get(req_str)
        if not resolver:
            res = EvidenceResolution(
                state=EvidenceState.UNKNOWN,
                requirement=req_str,
                reason=f"No resolver configured for requirement '{req_str}'.",
            )
        else:
            res = resolver(rule, observation, target_index, context)
        resolutions.append(res)
        if res.target_context:
            accumulated_context.update(res.target_context)

    # Check for failure / unknown
    for res in resolutions:
        if res.state is EvidenceState.UNSATISFIED:
            return RuleEvaluationResult(
                state=EvaluationState.NO_MATCH,
                reason=f"Requirement '{res.requirement}' unsatisfied: {res.reason}",
                evidence=tuple(resolutions),
                target_context=accumulated_context,
            )

    for res in resolutions:
        if res.state is EvidenceState.UNKNOWN:
            return RuleEvaluationResult(
                state=EvaluationState.INSUFFICIENT_EVIDENCE,
                reason=f"Requirement '{res.requirement}' unknown: {res.reason}",
                evidence=tuple(resolutions),
                target_context=accumulated_context,
            )

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="All evidence requirements satisfied.",
        evidence=tuple(resolutions),
        target_context=accumulated_context,
    )


class EvaluatorRegistry:
    """Registry mapping evaluator IDs to callable evaluators without eval or dynamic imports."""

    def __init__(self) -> None:
        self._evaluators: dict[str, RuleEvaluator] = {}

    def register(self, evaluator_id: str, evaluator: RuleEvaluator) -> None:
        if not evaluator_id or not isinstance(evaluator_id, str):
            raise ValueError("Invalid evaluator ID")
        if evaluator_id in self._evaluators:
            raise ValueError(f"Duplicate evaluator ID: {evaluator_id}")
        self._evaluators[evaluator_id] = evaluator

    def get(self, evaluator_id: str) -> RuleEvaluator:
        if evaluator_id not in self._evaluators:
            raise ValueError(f"Unknown evaluator: {evaluator_id}")
        return self._evaluators[evaluator_id]

    def has(self, evaluator_id: str) -> bool:
        return evaluator_id in self._evaluators

    def __contains__(self, evaluator_id: str) -> bool:
        return evaluator_id in self._evaluators


def get_default_evaluator_registry() -> EvaluatorRegistry:
    """Build default evaluator registry with standard deterministic evaluators."""
    registry = EvaluatorRegistry()
    registry.register("source_observation", source_observation_evaluator)
    registry.register("target_backed", target_backed_evaluator)
    return registry
