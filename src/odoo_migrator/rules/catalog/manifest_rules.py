"""Domain-grouped migration rules and evaluators (manifest_rules)."""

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
    visible_deps = _resolve_visible_dependencies(observation.module, declared_deps, target_index, context)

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
    evaluator_id="manifest_comodel_depend",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/manifest_comodel_dep.py",),
    negative_fixtures=("tests/fixtures/negative/manifest_valid_dep.py",),
)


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

    from odoo_migrator.migration_knowledge.enterprise_modules import is_known_enterprise_module
    from odoo_migrator.migration_knowledge.versioned_knowledge import get_module_remaps

    target_version = int(context.get("target_version", 19))
    merged_module_remaps = get_module_remaps(target_version)
    is_community_edition = getattr(target_index.metadata, "edition", "auto") == "community"

    items = []
    for dep in missing_deps:
        mapped_dep = merged_module_remaps.get(dep)
        can_auto_remap = bool(mapped_dep and target_index.has_module(mapped_dep))
        is_ent_dep = is_community_edition and not can_auto_remap and is_known_enterprise_module(dep, target_version)
        if is_ent_dep:
            msg = (
                f"Module dependency '{dep}' in __manifest__.py is an Odoo {target_version} Enterprise module, "
                "while target.edition is configured as 'community'. Switch target edition to 'enterprise' "
                "(and configure enterprise_path) or remove/replace the Enterprise dependency."
            )
            reason_txt = f"Manifest depends on Odoo Enterprise module '{dep}' while targeting Community edition."
        else:
            msg = f"Module dependency '{dep}' in __manifest__.py does not exist in target Odoo {target_version} source index."
            reason_txt = f"Manifest depends on absent module '{dep}'."
        items.append({
            "key": dep,
            "dependency": dep,
            "reason": reason_txt,
            "message": msg,
            "fix_policy": FixPolicy.SAFE_AUTO if can_auto_remap else FixPolicy.MANUAL,
            "fix_risk": FixRisk.MECHANICAL if can_auto_remap else FixRisk.SEMANTIC,
            "evidence": [
                Evidence(
                    evidence_type=EvidenceType.TARGET_SOURCE,
                    detail=f"Module '{dep}' is confirmed absent from complete target index.",
                    metadata={"dependency": dep, "is_complete_target": True, "is_enterprise_module": is_ent_dep},
                )
            ],
        })

    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=f"Found {len(missing_deps)} missing module dependencies in target Odoo {target_version} source index: {missing_deps}",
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


MAN19_MISSING_DEPEND = RuleDefinition(
    rule_id="MAN19-DEP-MISSING-001",
    title="Manifest dependency references target-missing module",
    explanation=(
        "A module dependency in __manifest__.py 'depends' does not exist "
        "in the target Odoo source index. This will cause an installation error."
    ),
    suggestion="Remove or replace the missing dependency. Verify the module was not renamed or merged.",
    observation_kinds=("MANIFEST_DEPENDS",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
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


MAN19_VERSION_PREFIX = RuleDefinition(
    rule_id="MAN19-VERSION-PREFIX-001",
    title="Manifest version prefix mismatch for target Odoo version",
    explanation=(
        "The manifest 'version' does not start with the target version prefix (e.g. '17.0.', '18.0.', or '19.0.'). "
        "Addon versions should be prefixed with '<target_version>.0.'."
    ),
    suggestion="Update the version string in __manifest__.py to start with '<target_version>.0.' (e.g. '17.0.1.0.0', '18.0.1.0.0', or '19.0.1.0.0').",
    observation_kinds=("MANIFEST_VERSION",),
    packs=("common", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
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
    visible_deps = _resolve_visible_dependencies(observation.module, declared_deps, target_index, context)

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


MAN19_DEP_XML_INHERIT = RuleDefinition(
    rule_id="MAN19-DEP-XML-INHERIT-001",
    title="XML view or template inherits from external module missing from manifest 'depends'",
    explanation=(
        "An XML view or QWeb template references an external module in inherit_id='module.xml_id', "
        "but that module is not present in the addon's __manifest__.py 'depends' closure."
    ),
    suggestion="Add the inherited view's module to 'depends' in __manifest__.py.",
    observation_kinds=("VIEW_INHERIT_ID",),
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
    evaluator_id="manifest_xml_inherit_depend",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/xml_view_inherit_missing.xml",),
    negative_fixtures=("tests/fixtures/negative/xml_view_inherit_valid.xml",),
)


def _eval_manifest_legacy_openerp(
    rule: Any,
    observation: Any,
    target_index: TargetSourceIndex | None,
    context: dict[str, Any],
) -> RuleEvaluationResult:
    """Match legacy __openerp__.py manifest files removed in modern Odoo versions."""
    if observation.kind != "MANIFEST_LEGACY_OPENERP":
        return RuleEvaluationResult(state=EvaluationState.NO_MATCH, reason="Not a MANIFEST_LEGACY_OPENERP observation.")
    target_version = int(context.get("target_version") or 19)
    return RuleEvaluationResult(
        state=EvaluationState.MATCH,
        reason=(
            f"Module '{observation.module}' uses legacy '__openerp__.py' instead of '__manifest__.py', "
            f"which is not discovered by Odoo {target_version} module loading."
        ),
        evidence=(
            EvidenceResolution(
                state=EvidenceState.SATISFIED,
                requirement=EvidenceRequirement.SOURCE_OBSERVATION,
                reason="Addon manifest filename is '__openerp__.py'.",
                details={"module": observation.module, "filename": "__openerp__.py"},
            ),
        ),
    )


MAN16_LEGACY_OPENERP_MANIFEST = RuleDefinition(
    rule_id="MAN16-LEGACY-OPENERP-MANIFEST-001",
    title="Legacy __openerp__.py manifest filename",
    explanation=(
        "Legacy '__openerp__.py' module manifests were replaced by '__manifest__.py' and are ignored "
        "by modern Odoo module discovery (Odoo 17+)."
    ),
    suggestion="Rename '__openerp__.py' to '__manifest__.py' and update its version prefix.",
    observation_kinds=("MANIFEST_LEGACY_OPENERP",),
    packs=("common", "14_to_15", "15_to_16", "16_to_17", "target_17", "target_18", "target_19"),
    from_min=14,
    from_max=18,
    to_min=17,
    to_max=19,
    scopes=(Scope.RUNTIME, Scope.DESCRIPTION),
    impact=Impact.BLOCKER,
    confidence=Confidence.CONFIRMED,
    fix_policy=FixPolicy.MANUAL,
    fix_risk=FixRisk.SEMANTIC,
    evidence_requirements=(EvidenceRequirement.SOURCE_OBSERVATION,),
    evaluator_id="manifest_legacy_openerp",
    lifecycle=RuleLifecycle.PROMOTED,
    positive_fixtures=("tests/fixtures/positive/manifest_legacy_openerp/__openerp__.py",),
    negative_fixtures=("tests/fixtures/negative/manifest_valid_version.py",),
)
