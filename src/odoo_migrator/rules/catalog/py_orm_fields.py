"""Domain-grouped migration rules and evaluators (py_orm_fields)."""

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
    get_ambiguous_renamed_fields,
    get_direct_renamed_fields,
    get_removed_core_fields,
    get_removed_or_renamed_sql_tables,
    get_sql_legacy_field_map,
    get_sql_legacy_tokens,
    get_unknown_field_parameters,
    remap_field_path,
    _resolve_visible_dependencies,
    _compose_project_view_arch,
)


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


PY16_DECORATOR_API_ONE = RuleDefinition(
    rule_id="PY16-DECO-API-ONE-001",
    title="Removed @api.one decorator",
    explanation=(
        "@api.one was removed in Odoo 13 and is absent in Odoo 17+. "
        "Code using this decorator will raise an AttributeError at runtime."
    ),
    suggestion="Remove the @api.one decorator. Methods now operate on recordsets directly.",
    observation_kinds=("FUNCTION", "CALL"),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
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
    declared_deps = set(context.get("project_dependencies", {}).get(observation.module, set()))
    project_dependencies = _resolve_visible_dependencies(observation.module, declared_deps, target_index, context)
    known_provider = KNOWN_COMODEL_MODULE_MAP.get(comodel)
    if known_provider and known_provider in project_dependencies:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Known comodel provider is declared in the addon's dependencies.")
    if target_index is not None and "project_dependencies" in context and target_index.has_model(comodel):
        provider_modules = {item.location.module for item in target_index.model_providers(comodel) if item.location.module}
        visible = provider_modules & project_dependencies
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
    evaluator_id="field_unknown_comodel",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_unknown_comodel.py",),
    negative_fixtures=("tests/fixtures/negative/py_normal_import.py",),
)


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
    evaluator_id="employee_contract_id",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_employee_contract.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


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
    target_version = int(context.get("target_version", 19))
    direct_renamed = get_direct_renamed_fields(target_version)
    field_name = data.get("attribute") or data.get("key") or data.get("name")
    if observation.kind == "FIELD_PATH_ACCESS":
        field_name = str(data.get("path") or "").split(".", 1)[0]
    replacement = direct_renamed.get((model_name, field_name))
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
                replacement = direct_renamed.get((owner_model, field_name))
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
            candidate = direct_renamed.get((owner_model, part))
            if candidate:
                field_name = part
                replacement = candidate
                resolved_path = resolution
                break
    if not replacement:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No confirmed direct field rename for this model.")
    project_fields = context.get("project_fields") or {}
    if model_name and field_name and field_name in project_fields.get(model_name, ()):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason=f"Field '{field_name}' is explicitly declared on '{model_name}' in custom project addons.",
        )
    if field_name == "ref" and (str(data.get("base") or "") == "env" or str(data.get("base") or "").endswith(".env")):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="env.ref() is an Odoo Environment method, not a model field.")
    if (
        observation.kind == "ATTRIBUTE_ACCESS"
        and data.get("resolved_model") == "account.payment"
        and field_name == "ref"
    ):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized SAFE_AUTO rule PY19-PAYMENT-REF-MEMO-001.",
        )
    if (
        observation.kind == "ATTRIBUTE_ACCESS"
        and data.get("resolved_model") == "res.users"
        and field_name == "groups_id"
    ):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized SAFE_AUTO rule PY19-USERS-GROUPS-ID-001.",
        )
    if (
        observation.kind == "ATTRIBUTE_ACCESS"
        and data.get("resolved_model") == "sale.order.line"
        and field_name == "tax_id"
    ):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized SAFE_AUTO rule PY19-SALE-LINE-TAX-ID-001.",
        )
    if (
        observation.kind == "ATTRIBUTE_ACCESS"
        and data.get("resolved_model") == "res.partner"
        and field_name == "mobile"
    ):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized SAFE_AUTO rule PY19-PARTNER-MOBILE-001.",
        )
    if (
        observation.kind == "ATTRIBUTE_ACCESS"
        and data.get("resolved_model") == "account.move"
        and field_name == "date_invoice"
    ):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized SAFE_AUTO rule PY19-MOVE-DATE-INVOICE-001.",
        )
    if (
        observation.kind == "ATTRIBUTE_ACCESS"
        and data.get("resolved_model") == "stock.picking"
        and field_name in {"move_ids_without_package", "move_lines"}
    ):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized SAFE_AUTO rule PY19-PICKING-MOVE-IDS-001.",
        )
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
        reason=f"{model_name}.{field_name} was renamed to {replacement} in Odoo {target_version}.",
        target_context=target_context,
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="Direct access is attached to a proven core model with a confirmed field rename.",
            details={"model": model_name, "field": field_name, "replacement": replacement, "base": data.get("base"), "xml": observation.kind == "XML_FIELD"},
        ),),
    )


PY19_DIRECT_RENAMED_FIELD_ACCESS = RuleDefinition(
    rule_id="PY19-DIRECT-RENAMED-FIELD-001",
    title="Direct access to a renamed Odoo core field",
    explanation=(
        "A direct attribute or dictionary access references a confirmed core field rename on a proven model. "
        "These accesses can fail at runtime even when decorators and related paths are valid."
    ),
    suggestion="Review the access and replace it with the target field name where the business meaning remains equivalent.",
    observation_kinds=("ATTRIBUTE_ACCESS", "DICT_ACCESS", "FIELD_PATH_ACCESS", "XML_FIELD"),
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
    evaluator_id="direct_renamed_field_access",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/py_direct_renamed_fields.py",
        "tests/fixtures/positive/xml_direct_renamed_fields.xml",
    ),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py", "tests/fixtures/negative/xml_list_view.xml"),
)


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
    target_version = int(context.get("target_version", 19))
    ambiguous_map = get_ambiguous_renamed_fields(target_version)
    field_name = data.get("attribute") or data.get("key") or data.get("name")
    if observation.kind == "FIELD_PATH_ACCESS":
        field_name = str(data.get("path") or "").split(".", 1)[0]
    if field_name not in ambiguous_map:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an ambiguous legacy field.")
    model_name = data.get("resolved_model") or (observation.context or {}).get("model_name")
    if model_name in {"account.payment", "account.move.line", "account.move"}:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Model is proven and handled by the model-aware rename rule.")
    project_fields = context.get("project_fields") or {}
    if model_name and field_name in project_fields.get(model_name, ()):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason=f"Field '{field_name}' is explicitly declared on '{model_name}' in custom project addons.",
        )
    replacement = ambiguous_map[field_name]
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


PY19_AMBIGUOUS_RENAMED_FIELD = RuleDefinition(
    rule_id="PY19-AMBIGUOUS-RENAMED-FIELD-001",
    title="Legacy field may be custom or supplied by an optional provider",
    explanation="A legacy-looking field reference cannot be tied to the core model required for a mechanical target-version rename.",
    suggestion="Confirm the owning model and provider dependency before choosing any replacement field.",
    observation_kinds=("ATTRIBUTE_ACCESS", "DICT_ACCESS", "FIELD_PATH_ACCESS", "FIELD"),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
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


def _eval_sql_schema_reference(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Report SQL touching known migration-sensitive columns without rewriting it."""
    if observation.kind != "SQL_EXECUTE":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not an SQL execute observation.")
    target_version = int(context.get("target_version", 19))
    sql_tokens = get_sql_legacy_tokens(target_version)
    sql_field_map = get_sql_legacy_field_map(target_version)
    removed_sql_tables = get_removed_or_renamed_sql_tables(target_version)
    data = observation.data or {}
    query = (data.get("query") or "").lower()
    expression = data.get("expression") or ""
    haystack = f"{query} {expression.lower()}"
    tokens = tuple(token for token in sql_tokens if token in haystack)
    tables = {str(table).lower() for table in (data.get("tables") or [])}
    legacy_tables = tuple(tbl for tbl in sorted(tables) if tbl in removed_sql_tables)
    target_schema: list[dict[str, Any]] = []
    for tbl in legacy_tables:
        target_schema.append({
            "table": tbl,
            "legacy_table": True,
            "remediation": removed_sql_tables[tbl],
        })
    if target_version >= 19 and "stock_move" in tables and re.search(r"\bscrapped\b", haystack):
        target_schema.append({
            "table": "stock_move",
            "legacy_column": "scrapped",
            "model": "stock.move",
            "replacement_exists": False,
            "remediation": "Column 'stock_move.scrapped' was removed in Odoo 19; check 'scrap_id IS NULL' or 'scrap_ids' instead.",
        })
    if target_index is not None and target_index.check_model_coverage().value == "complete_for_query":
        selected_columns = _sql_select_columns(str(data.get("query") or ""))
        for table in sorted(tables):
            for token in tokens:
                mapped = sql_field_map.get((table, token))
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
                    if (table, column) in sql_field_map:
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


PY19_SQL_SCHEMA_REFERENCE = RuleDefinition(
    rule_id="PY19-SQL-SCHEMA-REFERENCE-001",
    title="SQL references migration-sensitive Odoo field names",
    explanation=(
        "Raw SQL references columns whose ORM field names changed across Odoo versions. "
        "SQL cannot be rewritten safely without confirming the table, column, and business semantics."
    ),
    suggestion="Review the SQL against the target Odoo schema and migrate it manually; dynamic SQL requires extra review.",
    observation_kinds=("SQL_EXECUTE",),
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
    evaluator_id="sql_schema_reference",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_sql_schema_reference.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


def _eval_removed_core_field(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    if observation.kind not in ("ATTRIBUTE_ACCESS", "FIELD", "FIELD_PATH_ACCESS", "ORM_WRITE_FIELD"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a field access or declaration.")
    target_version = int(context.get("target_version", 19))
    removed_core = get_removed_core_fields(target_version)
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
                    rem = removed_core.get((owner_cand, name))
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
            candidate = removed_core.get((owner, part))
            if candidate:
                resolved_owner, name, remediation = owner, part, candidate
                break
    if remediation is None:
        base = str(data.get("base") or "")
        if name == "analytic_account_id":
            if any(base.endswith(sfx) for sfx in ("order_id", "order", "so")):
                resolved_owner = "sale.order"
                remediation = removed_core.get(("sale.order", name))
            elif any(base.endswith(sfx) for sfx in ("move_id", "invoice_id", "invoice")):
                resolved_owner = "account.move"
                remediation = removed_core.get(("account.move", name))
        elif name == "stock_valuation_layer_ids":
            resolved_owner = "stock.move"
            remediation = removed_core.get(("stock.move", name))
    if remediation is None:
        remediation = removed_core.get((resolved_owner, name))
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
    if (
        observation.kind == "ATTRIBUTE_ACCESS"
        and resolved_owner == "account.account"
        and name == "deprecated"
    ):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason="Handled by specialized SAFE_AUTO rule PY19-ACCOUNT-DEPRECATED-001.",
        )
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"{resolved_owner}.{name} is a removed or replaced Odoo {target_version} core field.",
        target_context={"model": resolved_owner, "field": name, "remediation": remediation, "classification": "removed_core_field"},
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason="A known removed core field is referenced on a proven model.",
            details={"model": resolved_owner, "field": name, "remediation": remediation},
        ),),
    )


PY19_REMOVED_CORE_FIELD = RuleDefinition(
    rule_id="PY19-REMOVED-CORE-FIELD-001",
    title="Known Odoo core field was removed or replaced",
    explanation="A custom addon references a core field known to be removed or semantically replaced in the target Odoo version.",
    suggestion="Review the target model and migrate the business behavior manually; no automatic field deletion is attempted.",
    observation_kinds=("ATTRIBUTE_ACCESS", "FIELD", "FIELD_PATH_ACCESS", "ORM_WRITE_FIELD"),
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
    evaluator_id="removed_core_field",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_removed_core_fields.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


def _eval_unknown_field_parameter(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a field declaration.")
    target_version = int(context.get("target_version", 19))
    keywords = observation.data.get("keywords") or {}
    unknown = sorted(set(keywords) & get_unknown_field_parameters(target_version))
    if not unknown:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason=f"No known Odoo {target_version}-invalid field parameter.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Field uses parameter(s) not accepted by Odoo {target_version}: {', '.join(unknown)}.",
        evidence=(EvidenceResolution(
            state=EvidenceState.SATISFIED,
            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
            reason=f"The field declaration contains a known invalid Odoo {target_version} parameter.",
            details={"parameters": unknown, "field": observation.data.get("name")},
        ),),
    )


PY19_UNKNOWN_FIELD_PARAMETER = RuleDefinition(
    rule_id="PY19-FIELD-UNKNOWN-PARAM-001",
    title="Field uses an invalid target Odoo parameter",
    explanation="Target Odoo versions ignore or reject several legacy/unknown field constructor parameters.",
    suggestion="Remove the invalid parameter or migrate it to the supported Odoo field API.",
    observation_kinds=("FIELD",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14, from_max=18, to_min=17, to_max=19,
    scopes=(Scope.RUNTIME,), impact=Impact.BLOCKER, confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL, fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="unknown_field_parameter", lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_unknown_field_parameter.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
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


PY19_INCONSISTENT_COMPUTE_STORE = RuleDefinition(
    rule_id="PY19-ORM-INCONSISTENT-COMPUTE-STORE-001",
    title="Computed fields mix stored and non-stored values",
    explanation="Odoo warns when one compute method serves fields with inconsistent store settings.",
    suggestion="Split the compute methods or align the store settings for all fields using the method.",
    observation_kinds=("FIELD",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14, from_max=18, to_min=17, to_max=19,
    scopes=(Scope.RUNTIME,), impact=Impact.BEHAVIOR, confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL, fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="inconsistent_compute_store", lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_inconsistent_compute_store.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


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
            new_path, reason = remap_field_path(path, model_name, target_version=target_version)
            if new_path != path:
                target_resolution = None
                if target_index is not None and model_name:
                    target_resolution = target_index.resolve_field_path(model_name, new_path)
                return RuleEvaluationResult(
                    state=EvaluationState.MATCH,
                    reason=f"Path '{path}' in @api.depends references renamed field ({reason}).",
                    target_context={"model": model_name, "original_path": path, "new_path": new_path},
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
            new_path, reason = remap_field_path(related, model_name, target_version=target_version)
            if new_path != related:
                target_resolution = None
                if target_index is not None and model_name:
                    target_resolution = target_index.resolve_field_path(model_name, new_path)
                return RuleEvaluationResult(
                    state=EvaluationState.MATCH,
                    reason=f"Related field path '{related}' references renamed field ({reason}).",
                    target_context={"model": model_name, "original_path": related, "new_path": new_path},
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
    evaluator_id="api_depends_renamed_path",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=(
        "tests/fixtures/positive/py_payslip_contract.py",
        "tests/fixtures/positive/py_decorator_field_paths.py",
    ),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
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


PY16_FIELD_PARAM_SELECT = RuleDefinition(
    rule_id="PY16-FIELD-PARAM-SELECT-001",
    title="Deprecated 'select' parameter in fields.* declaration",
    explanation=(
        "The 'select' parameter in fields.* was renamed to 'index'. "
        "In Odoo 19, 'select' is invalid and ignored or raises an error."
    ),
    suggestion="Replace 'select=True' with 'index=True' (or 'index=False').",
    observation_kinds=("FIELD",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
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


PY17_FIELD_PARAM_STATES = RuleDefinition(
    rule_id="PY17-FIELD-PARAM-STATES-001",
    title="Removed 'states' parameter in fields.* declaration",
    explanation=(
        "The 'states' parameter in fields.* declarations was removed in Odoo 17. "
        "Dynamic field states should be declared in views using invisible/readonly/required expressions."
    ),
    suggestion="Manually migrate readonly/required/invisible conditions to the relevant views, preserving their behavior before removing 'states'. Deleting it alone can change field behavior.",
    observation_kinds=("FIELD",),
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
    evaluator_id="field_param_states",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_field_states.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_field_no_states.py",
        "tests/fixtures/negative/py_normal_import.py",
    ),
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
        from odoo_migrator.migration_knowledge.versioned_knowledge import get_model_renames
        target_version = int(context.get("target_version", 19))
        model_renames = get_model_renames(target_version)
        can_auto_remap = all(
            m in model_renames
            and (target_index is None or target_index.has_model(model_renames[m]))
            for m in missing_models
        )
        first_missing = missing_models[0]
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=f"Referenced model '{first_missing}' is confirmed absent from target Odoo {target_version} source index.",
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


PY19_MODEL_INHERIT_MISSING = RuleDefinition(
    rule_id="PY19-MODEL-INHERIT-MISSING-001",
    title="Model inheritance or relational field references missing model",
    explanation=(
        "A model _inherit declaration or relational field comodel_name references a model "
        "that is confirmed absent from the complete target Odoo index and custom project addons."
    ),
    suggestion="Update the model reference to its target Odoo replacement or remove obsolete extensions.",
    observation_kinds=("MODEL_DECLARATION", "FIELD", "ENV_MODEL_LOOKUP"),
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
    packs=("common", "17_to_18", "target_18", "target_19"),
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
    evaluator_id="py_field_param_bool_string",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_field_param_bool_string.py",),
    negative_fixtures=("tests/fixtures/negative/py_field_param_bool_valid.py",),
)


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


PY17_ORM_NAME_GET = RuleDefinition(
    rule_id="PY17-ORM-NAME-GET-001",
    title="Deprecated/removed name_get() method on ORM model",
    explanation=(
        "Since Odoo 17, name_get() is deprecated in favor of computing 'display_name' via "
        "_compute_display_name(), and is removed in Odoo 19."
    ),
    suggestion="Replace name_get() with @api.depends(...) def _compute_display_name(self).",
    observation_kinds=("FUNCTION",),
    packs=("16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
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


PY19_ORM_SQL_CONSTRAINTS = RuleDefinition(
    rule_id="PY19-ORM-SQL-CONSTRAINTS-001",
    title="Deprecated _sql_constraints list on ORM model in Odoo 19",
    explanation=(
        "In Odoo 19, the legacy _sql_constraints class attribute is deprecated in favor of "
        "declarative models.Constraint attributes."
    ),
    suggestion="Migrate _sql_constraints entries to models.Constraint class attributes.",
    observation_kinds=("MODEL_SQL_CONSTRAINTS",),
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
    evaluator_id="py_sql_constraints",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_sql_constraints.py",),
    negative_fixtures=(
        "tests/fixtures/negative/py_constraint_class.py",
        "tests/fixtures/negative/py_api_model.py",
    ),
)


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
    evaluator_id="py_create_model_multi",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_008_batch_create/before/models/sale_order.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_008_batch_create/after/models/sale_order.py",),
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


PY19_RELATIONAL_MISSING_COMODEL = RuleDefinition(
    rule_id="PY19-RELATIONAL-MISSING-COMODEL-001",
    title="Relational field on new model missing comodel_name",
    explanation=(
        "A Many2one, One2many, or Many2many field on a model declaring '_name' without '_inherit' must "
        "specify a comodel_name (or 'related'). Otherwise Odoo raises AssertionError: unknown comodel_name '???'."
    ),
    suggestion="Specify the target comodel_name (e.g., 'res.company') or 'related' on the field.",
    observation_kinds=("FIELD",),
    packs=("common", "16_to_17", "17_to_18", "18_to_19", "target_17", "target_18", "target_19"),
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
    evaluator_id="py_relational_missing_comodel",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_012_py_relational_missing_comodel/before/models/demo.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_012_py_relational_missing_comodel/after/models/demo.py",),
)


def _eval_model_flush(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match env['model'].flush(...) calls removed in Odoo 19 in favor of .flush_model(...)."""
    if observation.kind != "CALL":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a CALL observation.")
    data = observation.data or {}
    if data.get("method") != "flush" or not data.get("resolved_model"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a proven Odoo model .flush() call.")
    callee = str(data.get("callee") or "")
    if not callee.startswith("None."):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Only env['model'].flush(...) is safe for auto-rewrite to .flush_model(...).")
    if "records" in (data.get("keywords") or {}) or len(data.get("arguments") or []) > 1:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Legacy flush() with records argument requires manual review.")
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason="Model.flush() was removed in Odoo 19 in favor of Model.flush_model().",
        target_context={
            "model": data.get("resolved_model"),
            "callee": callee,
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Call to removed env['model'].flush() detected.",
                details={"model": data.get("resolved_model"), "callee": callee},
            ),
        ),
    )


PY19_MODEL_FLUSH = RuleDefinition(
    rule_id="PY19-MODEL-FLUSH-001",
    title="Model.flush() removed in Odoo 19 (use flush_model())",
    explanation=(
        "In Odoo 19, BaseModel.flush() was removed. Model-level cache flushing via env['model'].flush(...) "
        "must use env['model'].flush_model(...)."
    ),
    suggestion="Replace \"self.env[...].flush(...)\" with \"self.env[...].flush_model(...)\".",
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
    evaluator_id="model_flush",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/before/models/payment.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_017_py_payment_ref_memo/after/models/payment.py",),
)


def _eval_batch_singleton_assumption(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match singleton self.field = self.other_field assumptions inside known batch methods."""
    if observation.kind != "BATCH_SINGLETON_ASSUMPTION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a BATCH_SINGLETON_ASSUMPTION observation.")
    data = observation.data or {}
    method = data.get("method") or ""
    read_attr = data.get("read_attr") or ""
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"Batch method '{method}' reads 'self.{read_attr}' and writes to 'self' outside a 'for rec in self:' "
            "loop and without 'self.ensure_one()', which raises ValueError: Expected singleton on multi-recordsets."
        ),
        target_context={"method": method, "read_attr": read_attr},
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Singleton field read/write on 'self' in batch method '{method}'.",
                details={"method": method, "read_attr": read_attr},
            ),
        ),
    )


PY19_BATCH_SINGLETON = RuleDefinition(
    rule_id="PY19-BATCH-SINGLETON-001",
    title="Singleton assumption on 'self' inside batch ORM method",
    explanation=(
        "A known batch method (_compute_*, create, write, _action_done, etc.) assigns to 'self.<field>' while "
        "reading 'self.<other_field>' outside a 'for rec in self:' loop and without 'self.ensure_one()'. "
        "When called on multiple records, Odoo raises ValueError: Expected singleton."
    ),
    suggestion="Iterate 'for rec in self:' or call 'self.ensure_one()' if single-record only.",
    observation_kinds=("BATCH_SINGLETON_ASSUMPTION",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BEHAVIOR,
    confidence=Confidence.MEDIUM,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="batch_singleton_assumption",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_008_batch_create/before/models/sale_order.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_008_batch_create/after/models/sale_order.py",),
)


def _eval_field_track_visibility(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match legacy track_visibility=... parameter on Odoo fields (replaced by tracking=True in Odoo 14+)."""
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD observation.")
    data = observation.data or {}
    keywords = data.get("keywords") or {}
    if "track_visibility" not in keywords:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Does not use track_visibility.")
    field_name = data.get("name") or ""
    val = keywords.get("track_visibility")
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"Field '{field_name}' uses removed parameter 'track_visibility={val!r}'; "
            f"Odoo {target_version} uses 'tracking=True' on mail.thread fields."
        ),
        target_context={
            "field_name": field_name,
            "track_visibility": val,
            "has_tracking": "tracking" in keywords,
        },
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"Field '{field_name}' declares legacy 'track_visibility' keyword.",
                details={"field_name": field_name, "track_visibility": val},
            ),
        ),
    )


PY16_FIELD_TRACK_VISIBILITY = RuleDefinition(
    rule_id="PY16-FIELD-TRACK-VISIBILITY-001",
    title="Removed 'track_visibility' field parameter (use 'tracking=True')",
    explanation=(
        "The 'track_visibility' field parameter ('onchange' / 'always') was replaced by 'tracking=True' "
        "in Odoo 14+ and is rejected or ignored in Odoo 17–19."
    ),
    suggestion="Replace track_visibility='onchange'/'always' with tracking=True (or remove track_visibility='never'/False).",
    observation_kinds=("FIELD",),
    packs=("common", "14_to_15", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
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
    evaluator_id="field_track_visibility",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_track_visibility.py",),
    negative_fixtures=("tests/fixtures/negative/py_field_index.py",),
)


def _eval_orm_fields_view_get(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match removed fields_view_get overrides or calls on Odoo ORM models (replaced by get_view/_get_view in Odoo 16+)."""
    obs_ctx = observation.context or {}
    data = observation.data or {}
    target_version = int(context.get("target_version") or 19)

    if observation.kind == "FUNCTION":
        if data.get("name") == "fields_view_get" and (obs_ctx.get("model_name") or obs_ctx.get("inherits")):
            model_name = obs_ctx.get("model_name") or "model"
            return RuleEvaluationResult(
                state=EvaluationState.MATCH,
                reason=(
                    f"Model '{model_name}' overrides 'fields_view_get()', which was removed in Odoo 16+ "
                    f"and never invoked in Odoo {target_version} (use '_get_view' or 'get_view')."
                ),
                target_context={"model": model_name, "kind": "override"},
                evidence=(
                    EvidenceResolution(
                        state=EvidenceState.SATISFIED,
                        requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                        reason=f"Method 'fields_view_get' defined on '{model_name}'.",
                        details={"model": model_name, "method": "fields_view_get"},
                    ),
                ),
            )
    elif observation.kind == "CALL":
        callee = str(data.get("callee") or "")
        if data.get("method") == "fields_view_get" and not callee.startswith("super."):
            if data.get("resolved_model") or obs_ctx.get("model_name") or "env[" in callee or callee.startswith("self."):
                return RuleEvaluationResult(
                    state=EvaluationState.MATCH,
                    reason=(
                        f"Call to removed ORM method 'fields_view_get()' raises AttributeError in Odoo {target_version}; "
                        "use 'get_view(view_id=..., view_type=...)' instead."
                    ),
                    target_context={"callee": callee, "kind": "call"},
                    evidence=(
                        EvidenceResolution(
                            state=EvidenceState.SATISFIED,
                            requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                            reason=f"Call to '{callee}' detected.",
                            details={"callee": callee},
                        ),
                    ),
                )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a fields_view_get override or ORM call.")


PY16_ORM_FIELDS_VIEW_GET = RuleDefinition(
    rule_id="PY16-ORM-FIELDS-VIEW-GET-001",
    title="Removed ORM method fields_view_get() (replaced by get_view / _get_view)",
    explanation=(
        "Since Odoo 16, BaseModel.fields_view_get() was removed and replaced by get_view() and _get_view() "
        "(which returns an (arch_etree, view) tuple instead of an XML string dict). Custom overrides of "
        "fields_view_get() are silently ignored or raise AttributeError when calling super()."
    ),
    suggestion="Migrate fields_view_get() overrides to _get_view(self, view_id=None, view_type='form', **options) or get_view().",
    observation_kinds=("FUNCTION", "CALL"),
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
    evaluator_id="orm_fields_view_get",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_fields_view_get.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


def _eval_orm_read_group(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match deprecated read_group() overrides on Odoo models in Odoo 19 (bypassed by web_read_group -> _read_group)."""
    if observation.kind != "FUNCTION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FUNCTION observation.")
    obs_ctx = observation.context or {}
    data = observation.data or {}
    if data.get("name") == "read_group" and (obs_ctx.get("model_name") or obs_ctx.get("inherits")):
        model_name = obs_ctx.get("model_name") or "model"
        return RuleEvaluationResult(
            state=EvaluationState.MATCH,
            reason=(
                f"Model '{model_name}' overrides deprecated 'read_group()'; in Odoo 19, web_read_group() "
                "calls '_read_group()' directly and bypasses custom read_group() overrides."
            ),
            target_context={"model": model_name},
            evidence=(
                EvidenceResolution(
                    state=EvidenceState.SATISFIED,
                    requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                    reason=f"Method 'read_group' overridden on '{model_name}'.",
                    details={"model": model_name, "method": "read_group"},
                ),
            ),
        )
    return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a read_group override.")


PY19_ORM_READ_GROUP = RuleDefinition(
    rule_id="PY19-ORM-READ-GROUP-001",
    title="Deprecated read_group() override bypassed by web_read_group() in Odoo 19",
    explanation=(
        "In Odoo 19, BaseModel.read_group() is deprecated and web_read_group() (used by list, kanban, pivot, "
        "and graph views) calls _read_group() directly instead of read_group(). Custom read_group() overrides "
        "no longer affect UI grouping."
    ),
    suggestion="Migrate custom grouping logic from read_group() to _read_group() or _read_group_select().",
    observation_kinds=("FUNCTION",),
    packs=("18_to_19", "target_19"),
    from_min=14,
    from_max=18,
    to_min=19,
    to_max=19,
    scopes=(Scope.RUNTIME,),
    impact=Impact.BEHAVIOR,
    confidence=Confidence.HIGH,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="orm_read_group",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/py_read_group.py",),
    negative_fixtures=("tests/fixtures/negative/py_api_model.py",),
)


def _eval_one2many_inverse_missing(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect One2many fields whose inverse_name does not exist on the target comodel."""
    if observation.kind != "FIELD":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FIELD observation.")
    data = observation.data or {}
    if data.get("type") != "One2many" or data.get("related"):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a non-related One2many field.")
    comodel = data.get("comodel")
    if not isinstance(comodel, str) or not comodel:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Comodel is not statically known.")
    keywords = data.get("keywords") or {}
    arguments = data.get("arguments") or []
    inverse_name = keywords.get("inverse_name")
    if inverse_name is None and len(arguments) >= 2:
        inverse_name = arguments[1]
    if not isinstance(inverse_name, str) or not inverse_name:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Inverse field name is not statically known.")
    if target_index is None or not target_index.has_model(comodel):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason=f"Target index lacks complete model definition for '{comodel}'.",
        )
    exists, certainty, _ = target_index.model_has_field(comodel, inverse_name)
    if exists or certainty is InheritanceCertainty.UNKNOWN:
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason=f"Inverse field '{inverse_name}' exists on '{comodel}' or inheritance is incomplete.",
        )
    project_fields = context.get("project_fields") or {}
    if inverse_name in (project_fields.get(comodel) or ()):
        return RuleEvaluationResult(
            state=EvaluationState.NO_MATCH,
            reason=f"Inverse field '{inverse_name}' is declared on '{comodel}' in custom project addons.",
        )
    obs_ctx = observation.context or {}
    model_name = obs_ctx.get("model_name") or "<unknown>"
    field_name = data.get("name") or "<unknown>"
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"One2many field '{model_name}.{field_name}' references inverse_name '{inverse_name}' on '{comodel}', "
            f"which is absent from target Odoo {context.get('target_version', 19)} and custom addons "
            "(for example, account.payment no longer delegates to account.move via _inherits in Odoo 18+)."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"One2many({comodel!r}, {inverse_name!r}) declared on '{model_name}.{field_name}'.",
                details={"model": model_name, "field": field_name, "comodel": comodel, "inverse_name": inverse_name},
            ),
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.TARGET_FIELD_PRESENT,
                reason=f"Field '{inverse_name}' confirmed absent on '{comodel}' in complete target index.",
                details={"comodel": comodel, "inverse_name": inverse_name},
            ),
        ),
    )


PY19_ONE2MANY_INVERSE_MISSING = RuleDefinition(
    rule_id="PY19-ONE2MANY-INVERSE-MISSING-001",
    title="One2many inverse_name missing on target comodel",
    explanation=(
        "A One2many field declares an inverse_name that does not exist on the target comodel in the target "
        "Odoo version or custom addons (for instance, account.payment removed _inherits={'account.move': 'move_id'} "
        "in Odoo 18+, so fields added only to account.move are no longer delegated to account.payment)."
    ),
    suggestion="Declare the inverse Many2one field directly on the target comodel (or update the One2many inverse_name).",
    observation_kinds=("FIELD",),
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
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_FIELD_PRESENT),
    evaluator_id="one2many_inverse_missing",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_023_py_one2many_inverse_missing/before/models/demo.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_023_py_one2many_inverse_missing/after/models/demo.py",),
)


_MAGIC_BASE_FIELDS = frozenset({"id", "display_name", "create_uid", "create_date", "write_uid", "write_date"})


def _eval_api_depends_field_missing(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Detect @api.depends() paths whose root field is absent from the model in target Odoo and custom addons."""
    if observation.kind != "FUNCTION":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a FUNCTION observation.")
    cls_ctx = observation.context or {}
    model_name = cls_ctx.get("model_name")
    if not model_name or target_index is None or not target_index.has_model(model_name):
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Model absent or unknown in target index.")
    data = observation.data or {}
    depends = data.get("depends") or []
    if not depends:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="No @api.depends arguments.")
    target_version = int(context.get("target_version") or 19)
    project_fields = context.get("project_fields") or {}
    custom_fields = project_fields.get(model_name) or ()
    missing_fields: list[str] = []
    for raw_path in depends:
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        path = raw_path.strip()
        new_path, _ = remap_field_path(path, model_name, target_version=target_version)
        if new_path != path:
            continue
        root_field = path.split(".")[0]
        if not root_field or root_field in _MAGIC_BASE_FIELDS or root_field in custom_fields:
            continue
        exists, certainty, _ = target_index.model_has_field(model_name, root_field)
        if not exists and certainty is not InheritanceCertainty.UNKNOWN and root_field not in missing_fields:
            missing_fields.append(root_field)
    if not missing_fields:
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="All @api.depends root fields resolved.")
    joined = ", ".join(missing_fields)
    method_name = data.get("name") or "<unknown>"
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"@api.depends on '{model_name}.{method_name}' references field(s) '{joined}' "
            f"confirmed absent from '{model_name}' in target Odoo {target_version} and custom addons."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason=f"@api.depends({depends!r}) declared on '{model_name}.{method_name}'.",
                details={"model": model_name, "method": method_name, "missing_fields": missing_fields},
            ),
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.TARGET_FIELD_PRESENT,
                reason=f"Field(s) '{joined}' confirmed absent on '{model_name}' in target index.",
                details={"model": model_name, "missing_fields": missing_fields},
            ),
        ),
    )


PY19_API_DEPENDS_FIELD_MISSING = RuleDefinition(
    rule_id="PY19-API-DEPENDS-FIELD-MISSING-001",
    title="@api.depends references field absent from model in target Odoo",
    explanation=(
        "A @api.depends(...) decorator references a field that does not exist on the target model in the target "
        "Odoo version or custom addons (for instance, account.payment removed _inherits={'account.move': 'move_id'} "
        "in Odoo 18+, so move fields like 'line_ids' must be referenced as 'move_id.line_ids')."
    ),
    suggestion="Update the @api.depends(...) path to reference the valid field or relation (e.g., 'move_id.line_ids').",
    observation_kinds=("FUNCTION",),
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
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION, EvidenceRequirement.TARGET_FIELD_PRESENT),
    evaluator_id="api_depends_field_missing",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/incidents/inc_024_py_api_depends_field_missing/before/models/demo.py",),
    negative_fixtures=("tests/fixtures/incidents/inc_024_py_api_depends_field_missing/after/models/demo.py",),
)
