"""Deterministic rule evaluation engine producing structured findings."""

from typing import Any, Iterable

from odoo_migrator.domain.enums import EvidenceType, FixPolicy, Scope
from odoo_migrator.domain.evidence import Evidence
from odoo_migrator.domain.finding import Finding, compute_fingerprint
from odoo_migrator.rules.evaluation import (
    EvaluationState,
    EvaluatorRegistry,
    EvidenceState,
    RuleEvaluationResult,
    get_default_evaluator_registry,
)
from odoo_migrator.rules.registry import RuleDefinition, RuleRegistry
from odoo_migrator.rules.scope import ScopePolicy
from odoo_migrator.scanners.models import Observation
from odoo_migrator.target_index.builder import TargetSourceIndex


def map_source_evidence_type(scanner: str) -> EvidenceType:
    """Map scanner origin to typed EvidenceType without treating everything as AST."""
    mapping = {
        "python_ast": EvidenceType.AST,
        "xml_lxml": EvidenceType.XML,
        "manifest": EvidenceType.MANIFEST,
        "javascript_syntax": EvidenceType.ASSET,
        "scss_syntax": EvidenceType.ASSET,
        "sql_file": EvidenceType.ASSET,
        "description_html": EvidenceType.ASSET,
        "csv": EvidenceType.MANIFEST,
    }
    return mapping.get(scanner, EvidenceType.HEURISTIC)


class RuleEvaluationError(RuntimeError):
    """Raised when a rule evaluator crashes unexpectedly (fail-closed scan boundary)."""


class RuleEngine:
    """Evaluates scanner observations against active promoted rules."""

    def __init__(
        self,
        registry: RuleRegistry,
        evaluators: EvaluatorRegistry | None = None,
        scope_policy: ScopePolicy | None = None,
    ) -> None:
        self.registry = registry
        self.evaluators = evaluators or get_default_evaluator_registry()
        self.scope_policy = scope_policy or ScopePolicy()

    def evaluate(
        self,
        observations: Iterable[Observation],
        target_index: TargetSourceIndex | None = None,
        source_version: int = 16,
        target_version: int = 19,
        project_context: dict[str, Any] | None = None,
        only_rule_ids: set[str] | frozenset[str] | None = None,
    ) -> list[Finding]:
        """
        Evaluate observations against active rules for the given transition.
        Returns deterministically sorted findings only after evaluator MATCH.
        """
        findings: list[Finding] = []
        obs_list = list(observations)
        active_rules = self.registry.active(source_version, target_version)
        if only_rule_ids is not None:
            active_rules = [r for r in active_rules if r.rule_id in only_rule_ids]

        # Precompute observation index by kind and module-level referenced comodels
        unloaded_files = (project_context or {}).get("unloaded_files") or {}
        existing_comodels = (project_context or {}).get("project_field_comodels")
        module_comodels: dict[str, set[str]] = {}
        project_field_comodels: dict[tuple[str, str], str] | None = None
        related_fields: dict[tuple[str, str], str] = {}
        obs_by_kind: dict[str, list[Observation]] = {}
        for obs in obs_list:
            obs_by_kind.setdefault(obs.kind, []).append(obs)
            if obs.kind == "FIELD" and obs.data:
                rel_file = str(getattr(obs, "file", "") or "").lstrip("./")
                if rel_file in unloaded_files.get(obs.module, ()):
                    continue
                model_name = (obs.context or {}).get("model_name")
                field_name = obs.data.get("name")
                comodel = obs.data.get("comodel")
                related = obs.data.get("related")
                if comodel and isinstance(comodel, str):
                    module_comodels.setdefault(obs.module, set()).add(comodel)
                    if isinstance(model_name, str) and isinstance(field_name, str):
                        if existing_comodels is None or existing_comodels.get((model_name, field_name)) != comodel:
                            if project_field_comodels is None:
                                project_field_comodels = dict(existing_comodels or {})
                            project_field_comodels[(model_name, field_name)] = comodel
                elif isinstance(related, str) and "." in related and isinstance(model_name, str) and isinstance(field_name, str):
                    if existing_comodels is None or (model_name, field_name) not in existing_comodels:
                        related_fields[(model_name, field_name)] = related

        if related_fields:
            if project_field_comodels is None:
                project_field_comodels = dict(existing_comodels or {})
            for _ in range(4):
                progressed = False
                for (cur_model, fname), rel_path in related_fields.items():
                    if (cur_model, fname) in project_field_comodels:
                        continue
                    m: str | None = cur_model
                    for step in rel_path.split("."):
                        if not m or not step:
                            m = None
                            break
                        next_m = project_field_comodels.get((m, step))
                        if next_m is None and target_index is not None:
                            exists, _, defs = target_index.model_has_field(m, step)
                            comodels = {d.comodel for d in defs if d.comodel}
                            if exists and len(comodels) == 1:
                                next_m = str(next(iter(comodels)))
                        if next_m is None and step == "company_id":
                            next_m = "res.company"
                        m = next_m
                    if m:
                        project_field_comodels[(cur_model, fname)] = m
                        progressed = True
                if not progressed:
                    break

        eval_context: dict[str, Any] = {
            "source_version": source_version,
            "target_version": target_version,
            "module_comodels": module_comodels,
        }
        if project_context:
            eval_context.update(project_context)
        eval_context["project_field_comodels"] = (
            project_field_comodels if project_field_comodels is not None else (existing_comodels or {})
        )

        for rule in active_rules:
            evaluator = self.evaluators.get(rule.evaluator_id)
            seen_kinds: set[str] = set()
            for kind in rule.observation_kinds:
                if kind in seen_kinds:
                    continue
                seen_kinds.add(kind)
                for observation in obs_by_kind.get(kind, ()):
                    obs_scope = Scope(observation.scope)
                    if not self.scope_policy.is_applicable(rule.scopes, obs_scope, allow_test_demo=True):
                        continue

                    try:
                        result = evaluator(rule, observation, target_index, eval_context)
                    except Exception as exc:
                        loc = getattr(observation, "span", None)
                        line_no = getattr(loc, "start_line", "?") if loc is not None else "?"
                        raise RuleEvaluationError(
                            f"Evaluator '{rule.evaluator_id}' for rule '{rule.rule_id}' failed on "
                            f"{observation.file}:{line_no}: {exc}"
                        ) from exc

                    # Findings are ONLY created when the evaluator confirms MATCH
                    if result.state is EvaluationState.MATCH:
                        if result.items:
                            for item in result.items:
                                findings.append(self._create_finding(rule, observation, result, item=item))
                        else:
                            findings.append(self._create_finding(rule, observation, result))

        seen_fps: set[str] = set()
        deduped_findings: list[Finding] = []
        for f_item in sorted(
            findings,
            key=lambda item: (item.file_path, item.start_line, item.rule_id, item.fingerprint),
        ):
            if f_item.fingerprint not in seen_fps:
                seen_fps.add(f_item.fingerprint)
                deduped_findings.append(f_item)
        return deduped_findings

    def _create_finding(
        self,
        rule: RuleDefinition,
        observation: Observation,
        result: RuleEvaluationResult,
        item: dict[str, Any] | None = None,
    ) -> Finding:
        line = observation.span.line if observation.span and observation.span.line else 1
        item_key = (
            item.get("key") or item.get("dependency") or item.get("name") or item.get("id")
            if item
            else ""
        )
        locator = f"{observation.kind}:{line}:{item_key}" if item_key else f"{observation.kind}:{line}"
        # Findings must remain identical between the scan path (module-relative
        # files) and fix/propose (absolute files). Include the module in the
        # identity and normalize both forms to the same module-relative path so
        # identical filenames in different addons never deduplicate together.
        identity_file = self._finding_identity_file(observation)
        fingerprint = compute_fingerprint(rule.rule_id, identity_file, locator)
        obs_scope = Scope(observation.scope)
        calibrated_impact = self.scope_policy.calibrate_impact(rule.impact, obs_scope)
        calibrated_confidence = self.scope_policy.calibrate_confidence(rule.confidence, obs_scope)

        # Source evidence
        source_ev_type = map_source_evidence_type(observation.scanner)
        source_detail = item.get("reason") if item and "reason" in item else f"Source observation matched '{observation.kind}'."
        item_meta = {
            k: v
            for k, v in (item or {}).items()
            if k not in ("evidence", "reason", "message", "fix_policy", "fix_risk")
        }
        source_ev = Evidence(
            evidence_type=source_ev_type,
            detail=source_detail,
            source_location=f"{observation.file}:{line}",
            metadata={"scanner": observation.scanner, "kind": observation.kind, **item_meta},
        )
        evidence_list: list[Evidence] = [source_ev]

        # Target evidence (for rules requiring target evidence)
        item_ev = item.get("evidence") if item else None
        if item_ev:
            for ev in item_ev:
                evidence_list.append(ev)
        else:
            for res in result.evidence:
                req_name = res.requirement.value if hasattr(res.requirement, "value") else str(res.requirement)
                if req_name != "source_observation" and res.state is EvidenceState.SATISFIED:
                    evidence_list.append(
                        Evidence(
                            evidence_type=EvidenceType.TARGET_SOURCE,
                            detail=res.reason,
                            metadata=dict(res.details) if res.details else {},
                        )
                    )

        target_context = {
            k: v
            for k, v in dict(result.target_context).items()
            if k not in ("fix_policy", "fix_risk")
        }
        if observation.module:
            target_context.setdefault("source_provider", observation.module)
        if observation.span is not None:
            target_context.setdefault("source_file", observation.file)
            target_context.setdefault("source_line", observation.span.line)
            target_context.setdefault("source_column", observation.span.column)
            if observation.span.end_line is not None:
                target_context.setdefault("source_end_line", observation.span.end_line)
            if observation.span.end_column is not None:
                target_context.setdefault("source_end_column", observation.span.end_column)
        for src_dict in (observation.context, observation.data):
            if not isinstance(src_dict, dict):
                continue
            for key in (
                "model",
                "field",
                "method",
                "class",
                "view_xmlid",
                "xml_id",
                "record_id",
                "symbol",
                "param",
                "params",
                "parameter",
                "attr",
                "attribute",
                "tag",
                "xpath",
                "marker",
                "key",
                "name",
            ):
                val = src_dict.get(key)
                if val not in (None, "", [], {}):
                    target_context.setdefault(key, val)
        providers = target_context.get("target_providers")
        if isinstance(providers, (list, tuple)) and len(providers) == 1:
            target_context.setdefault("target_provider", providers[0])
        if item:
            target_context.update({
                k: v
                for k, v in item.items()
                if k not in ("evidence", "reason", "fix_policy", "fix_risk")
            })

        effective_fix_policy = (
            (item.get("fix_policy") if item else None)
            or result.target_context.get("fix_policy")
            or rule.fix_policy
        )
        if obs_scope in (Scope.TEST, Scope.DEMO, Scope.VENDOR, Scope.GENERATED) or (
            obs_scope is Scope.DESCRIPTION and Scope.DESCRIPTION not in rule.scopes
        ):
            effective_fix_policy = FixPolicy.MANUAL
        effective_fix_risk = (
            (item.get("fix_risk") if item else None)
            or result.target_context.get("fix_risk")
            or rule.fix_risk
        )

        if item and "message" in item:
            message = item["message"]
        elif result.reason and result.reason != "Source observation matches structural rule contract.":
            message = result.reason
        else:
            message = rule.explanation

        effective_suggestion = (
            (item.get("suggestion") if item else None)
            or (item.get("remediation") if item else None)
            or result.target_context.get("remediation")
            or result.target_context.get("suggestion")
            or rule.suggestion
        )

        end_line = (
            observation.span.end_line
            if observation.span and observation.span.end_line and observation.span.end_line >= line
            else line
        )
        return Finding(
            id=fingerprint,
            rule_id=rule.rule_id,
            file_path=observation.file,
            start_line=line,
            end_line=end_line,
            fingerprint=fingerprint,
            impact=calibrated_impact,
            confidence=calibrated_confidence,
            scope=obs_scope,
            title=rule.title,
            message=message,
            suggestion=effective_suggestion,
            fix_policy=effective_fix_policy,
            fix_risk=effective_fix_risk,
            evidence=evidence_list,
            target_context=target_context,
            metadata={
                "evaluation": result.state.value,
                **({"module": observation.module} if observation.module and observation.module != "custom" else {}),
                **({"item": item_key} if item_key else {}),
            },
        )

    @staticmethod
    def _finding_identity_file(observation: Observation) -> str:
        """Return a stable module-relative identity for a source observation."""
        file_path = str(observation.file).replace("\\", "/")
        module = str(observation.module or "").strip("/")
        if not module:
            return file_path
        marker = f"/{module}/"
        if marker in file_path:
            relative = file_path.split(marker, 1)[1]
        elif file_path == module:
            relative = ""
        elif file_path.startswith(f"{module}/"):
            relative = file_path[len(module) + 1:]
        else:
            relative = file_path.lstrip("/")
        return f"{module}/{relative}" if relative else module
