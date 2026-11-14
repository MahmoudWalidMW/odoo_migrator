"""Campaign state machine, loop governor, and resumable persistence."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from odoo_migrator.domain.report import MigrationReport
from odoo_migrator.fixers.atomic import atomic_write_text
from odoo_migrator.reporting.json_report import read_json_report
from odoo_migrator.rules.starter_rules import get_starter_rule_registry

from .classifier import (
    ClassifiedFailure,
    FailureClassificationCategory,
    classify_runtime_failure,
    scaffold_candidate_incident,
)
from .config import (
    DEFAULT_CAMPAIGNS_ROOT,
    CampaignConfig,
    CampaignEnvironmentConfig,
)
from .db_manager import DisposableDbManager
from .interventions import ManualInterventionLedger, ManualInterventionRecord
from .log_parser import log_has_module_errors, parse_odoo_install_log
from .odoo_harness import (
    ModuleTestValidationStatus,
    OdooInstallAttemptResult,
    OdooRuntimeHarness,
    OdooTestAttemptResult,
)
from .roster import ModuleRoster, build_module_roster
from .verifier import (
    ImprovementVerificationResult,
    run_fresh_working_copy_scan_and_safe_fix,
    verify_migrator_improvement,
)
from .workspace import WorkspaceManager


class CampaignStatus(StrEnum):
    INITIALIZED = "initialized"
    READY_FOR_INSTALL = "ready_for_install"
    AWAITING_AGENT_ACTION = "awaiting_agent_action"
    COMPLETED_SUCCESS = "completed_success"
    STOPPED_AMBIGUOUS_BUSINESS_DECISION = "stopped_ambiguous_business_decision"
    STOPPED_EXTERNAL_OR_RUNTIME_BLOCKER = "stopped_external_or_runtime_blocker"
    STOPPED_REPEATED_FAILURE_SIGNATURE = "stopped_repeated_failure_signature"
    STOPPED_NO_PROGRESS = "stopped_no_progress"
    STOPPED_MAX_ITERATIONS = "stopped_max_iterations"
    STOPPED_DEPENDENCY_BLOCKER = "stopped_dependency_blocker"


class ModuleCampaignStatus(StrEnum):
    PENDING = "pending"
    SKIPPED_NOT_INSTALLABLE = "skipped_not_installable"
    VERIFIED_INSTALLED = "verified_installed"
    FAILED_INSTALL = "failed_install"
    BLOCKED_MISSING_DEPENDENCY = "blocked_missing_dependency"
    BLOCKED_DEPENDENCY_CYCLE = "blocked_dependency_cycle"


@dataclass
class TraceabilityLink:
    """Links a runtime installation failure to its incident, promoted rule, and verification."""

    failure_signature: str
    module: str
    incident_id: str
    rule_id: str
    fix_policy: str
    verified_on_fresh_copy: bool
    verified_at: str
    change_kind: str = "new_rule"
    regression_tests: list[str] = field(default_factory=list)
    version_applicability: str = ""
    installation_outcome: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "failure_signature": self.failure_signature,
            "module": self.module,
            "incident_id": self.incident_id,
            "rule_id": self.rule_id,
            "fix_policy": self.fix_policy,
            "verified_on_fresh_copy": self.verified_on_fresh_copy,
            "verified_at": self.verified_at,
            "change_kind": self.change_kind,
            "regression_tests": list(self.regression_tests),
            "version_applicability": self.version_applicability,
            "installation_outcome": self.installation_outcome,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TraceabilityLink":
        return cls(
            failure_signature=str(data["failure_signature"]),
            module=str(data["module"]),
            incident_id=str(data["incident_id"]),
            rule_id=str(data["rule_id"]),
            fix_policy=str(data["fix_policy"]),
            verified_on_fresh_copy=bool(data["verified_on_fresh_copy"]),
            verified_at=str(data["verified_at"]),
            change_kind=str(data.get("change_kind", "new_rule")),
            regression_tests=list(data.get("regression_tests", [])),
            version_applicability=str(data.get("version_applicability", "")),
            installation_outcome=str(data.get("installation_outcome", "")),
        )


@dataclass
class IterationRecord:
    """Audit record for a single scan -> fix -> fresh Odoo install iteration."""

    iteration: int
    working_tree_sha256: str
    rule_set_fingerprint: str
    static_findings_total: int
    safe_fixes_applied: int
    manual_interventions_replayed: int
    install_attempts: list[dict[str, Any]] = field(default_factory=list)
    test_attempts: list[dict[str, Any]] = field(default_factory=list)
    verified_installed_modules: list[str] = field(default_factory=list)
    failed_modules: list[str] = field(default_factory=list)
    module_test_statuses: dict[str, str] = field(default_factory=dict)
    total_tests_run: int = 0
    at_install_tests_run: int = 0
    post_install_tests_run: int = 0
    total_test_failures: int = 0
    total_test_errors: int = 0
    failed_test_modules: list[str] = field(default_factory=list)
    tests_not_run_modules: list[str] = field(default_factory=list)
    classified_failures: list[dict[str, Any]] = field(default_factory=list)
    failure_signatures: list[str] = field(default_factory=list)
    timestamp: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "iteration": self.iteration,
            "working_tree_sha256": self.working_tree_sha256,
            "rule_set_fingerprint": self.rule_set_fingerprint,
            "static_findings_total": self.static_findings_total,
            "safe_fixes_applied": self.safe_fixes_applied,
            "manual_interventions_replayed": self.manual_interventions_replayed,
            "install_attempts": list(self.install_attempts),
            "test_attempts": list(self.test_attempts),
            "verified_installed_modules": list(self.verified_installed_modules),
            "failed_modules": list(self.failed_modules),
            "module_test_statuses": dict(self.module_test_statuses),
            "total_tests_run": self.total_tests_run,
            "at_install_tests_run": self.at_install_tests_run,
            "post_install_tests_run": self.post_install_tests_run,
            "total_test_failures": self.total_test_failures,
            "total_test_errors": self.total_test_errors,
            "failed_test_modules": list(self.failed_test_modules),
            "tests_not_run_modules": list(self.tests_not_run_modules),
            "classified_failures": list(self.classified_failures),
            "failure_signatures": list(self.failure_signatures),
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IterationRecord":
        return cls(
            iteration=int(data["iteration"]),
            working_tree_sha256=str(data["working_tree_sha256"]),
            rule_set_fingerprint=str(data["rule_set_fingerprint"]),
            static_findings_total=int(data["static_findings_total"]),
            safe_fixes_applied=int(data["safe_fixes_applied"]),
            manual_interventions_replayed=int(data["manual_interventions_replayed"]),
            install_attempts=list(data.get("install_attempts", [])),
            test_attempts=list(data.get("test_attempts", [])),
            verified_installed_modules=list(data.get("verified_installed_modules", [])),
            failed_modules=list(data.get("failed_modules", [])),
            module_test_statuses=dict(data.get("module_test_statuses", {})),
            total_tests_run=int(data.get("total_tests_run", 0)),
            at_install_tests_run=int(data.get("at_install_tests_run", 0)),
            post_install_tests_run=int(data.get("post_install_tests_run", 0)),
            total_test_failures=int(data.get("total_test_failures", 0)),
            total_test_errors=int(data.get("total_test_errors", 0)),
            failed_test_modules=list(data.get("failed_test_modules", [])),
            tests_not_run_modules=list(data.get("tests_not_run_modules", [])),
            classified_failures=list(data.get("classified_failures", [])),
            failure_signatures=list(data.get("failure_signatures", [])),
            timestamp=str(data.get("timestamp", "")),
        )


@dataclass
class CampaignState:
    """Resumable campaign state persisted to `<campaign_dir>/campaign_state.json`."""

    config: CampaignConfig
    status: CampaignStatus
    current_iteration: int
    customer_snapshot_sha256: str
    working_tree_sha256: str
    roster: dict[str, Any]
    module_statuses: dict[str, str]
    module_test_statuses: dict[str, str] = field(default_factory=dict)
    iterations: list[IterationRecord] = field(default_factory=list)
    traceability_links: list[TraceabilityLink] = field(default_factory=list)
    regression_suite_result: dict[str, Any] = field(default_factory=dict)
    git_metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
    stopping_reason: str = ""
    next_recommended_action: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "config": self.config.to_dict(),
            "status": str(self.status.value),
            "current_iteration": self.current_iteration,
            "customer_snapshot_sha256": self.customer_snapshot_sha256,
            "working_tree_sha256": self.working_tree_sha256,
            "roster": dict(self.roster),
            "module_statuses": dict(sorted(self.module_statuses.items())),
            "module_test_statuses": dict(sorted(self.module_test_statuses.items())),
            "iterations": [it.to_dict() for it in self.iterations],
            "traceability_links": [t.to_dict() for t in self.traceability_links],
            "regression_suite_result": dict(self.regression_suite_result),
            "git_metadata": dict(self.git_metadata),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "stopping_reason": self.stopping_reason,
            "next_recommended_action": dict(self.next_recommended_action),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CampaignState":
        return cls(
            config=CampaignConfig.from_dict(data["config"]),
            status=CampaignStatus(data["status"]),
            current_iteration=int(data["current_iteration"]),
            customer_snapshot_sha256=str(data["customer_snapshot_sha256"]),
            working_tree_sha256=str(data["working_tree_sha256"]),
            roster=dict(data["roster"]),
            module_statuses=dict(data["module_statuses"]),
            module_test_statuses=dict(
                data.get(
                    "module_test_statuses",
                    {k: str(ModuleTestValidationStatus.TESTS_NOT_RUN.value) for k in data.get("module_statuses", {})},
                )
            ),
            iterations=[IterationRecord.from_dict(x) for x in data.get("iterations", [])],
            traceability_links=[TraceabilityLink.from_dict(x) for x in data.get("traceability_links", [])],
            regression_suite_result=dict(data.get("regression_suite_result", {})),
            git_metadata=dict(data.get("git_metadata", {})),
            created_at=str(data.get("created_at", "")),
            updated_at=str(data.get("updated_at", "")),
            stopping_reason=str(data.get("stopping_reason", "")),
            next_recommended_action=dict(data.get("next_recommended_action", {})),
        )


def derive_campaign_id(
    customer_addons_path: str | Path,
    from_version: int = 16,
    to_version: int = 19,
) -> str:
    resolved = str(Path(customer_addons_path).resolve())
    slug = Path(resolved).name.lower()
    slug_clean = "".join(c for c in slug if c.isalnum())[:3] or "prj"
    key = f"{resolved}|{int(from_version)}->{int(to_version)}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:3]
    return f"{slug_clean}{int(target_ver_short := to_version)}{digest}"[:8].ljust(8, "0")


class CampaignGovernor:
    """Coordinates workspace isolation, static scan/fix, fresh Odoo install, and stopping conditions."""

    def __init__(
        self,
        campaign_dir: str | Path,
        psql_runner: Callable | None = None,
        odoo_process_runner: Callable | None = None,
    ) -> None:
        self.campaign_dir = Path(campaign_dir).resolve()
        self.state_file = self.campaign_dir / "campaign_state.json"
        self.next_action_file = self.campaign_dir / "next_action.json"
        self._psql_runner = psql_runner
        self._odoo_process_runner = odoo_process_runner

    @classmethod
    def init_campaign(
        cls,
        customer_addons_path: str | Path,
        env_cfg: CampaignEnvironmentConfig,
        campaigns_root: str | Path = DEFAULT_CAMPAIGNS_ROOT,
        campaign_id: str | None = None,
        psql_runner: Callable | None = None,
        odoo_process_runner: Callable | None = None,
    ) -> "CampaignGovernor":
        cid = campaign_id or derive_campaign_id(
            customer_addons_path,
            from_version=env_cfg.from_version,
            to_version=env_cfg.to_version,
        )
        c_dir = (Path(campaigns_root).resolve() / cid).resolve()
        cfg = CampaignConfig(
            campaign_id=cid,
            customer_addons_path=str(Path(customer_addons_path).resolve()),
            campaign_dir=str(c_dir),
            env=env_cfg,
        )
        ws = WorkspaceManager(cfg)
        cust_sha, work_sha = ws.initialize()
        roster = build_module_roster(
            ws.working_dir,
            community_path=env_cfg.community_path,
            enterprise_path=env_cfg.enterprise_path,
            target_version=env_cfg.to_version,
        )
        mod_statuses = cls._initial_module_statuses(roster)
        mod_test_statuses = {name: str(ModuleTestValidationStatus.TESTS_NOT_RUN.value) for name in roster.modules}

        gov = cls(c_dir, psql_runner=psql_runner, odoo_process_runner=odoo_process_runner)
        status = CampaignStatus.INITIALIZED
        stop_reason = ""
        next_act: dict[str, Any] = {"action": "scan_and_fix"}

        if roster.duplicate_conflicts:
            status = CampaignStatus.STOPPED_DEPENDENCY_BLOCKER
            stop_reason = f"Duplicate custom modules: {', '.join(roster.duplicate_conflicts)}"
            next_act = {"action": "stop", "reason": stop_reason}
        elif roster.dependency_cycles:
            status = CampaignStatus.STOPPED_DEPENDENCY_BLOCKER
            stop_reason = f"Dependency cycle detected: {roster.dependency_cycles}"
            next_act = {"action": "stop", "reason": stop_reason}

        now_iso = datetime.now(timezone.utc).isoformat()
        state = CampaignState(
            config=cfg,
            status=status,
            current_iteration=0,
            customer_snapshot_sha256=cust_sha,
            working_tree_sha256=work_sha,
            roster=roster.to_dict(),
            module_statuses=mod_statuses,
            module_test_statuses=mod_test_statuses,
            created_at=now_iso,
            updated_at=now_iso,
            stopping_reason=stop_reason,
            next_recommended_action=next_act,
        )
        gov.save_state(state)
        return gov

    @staticmethod
    def _initial_module_statuses(roster: ModuleRoster) -> dict[str, str]:
        statuses: dict[str, str] = {}
        cycle_mods = {m for cyc in roster.dependency_cycles for m in cyc}
        for name, mod in roster.modules.items():
            if not mod.installable:
                statuses[name] = str(ModuleCampaignStatus.SKIPPED_NOT_INSTALLABLE.value)
            elif name in roster.blocked_missing_deps:
                statuses[name] = str(ModuleCampaignStatus.BLOCKED_MISSING_DEPENDENCY.value)
            elif name in cycle_mods:
                statuses[name] = str(ModuleCampaignStatus.BLOCKED_DEPENDENCY_CYCLE.value)
            else:
                statuses[name] = str(ModuleCampaignStatus.PENDING.value)
        return statuses

    def load_state(self) -> CampaignState:
        if not self.state_file.is_file():
            raise FileNotFoundError(f"Campaign state file not found: {self.state_file}")
        return CampaignState.from_dict(json.loads(self.state_file.read_text(encoding="utf-8")))

    def save_state(self, state: CampaignState) -> None:
        self.campaign_dir.mkdir(parents=True, exist_ok=True)
        now_iso = datetime.now(timezone.utc).isoformat()
        if not state.created_at:
            state.created_at = now_iso
        state.updated_at = now_iso
        atomic_write_text(self.state_file, json.dumps(state.to_dict(), indent=2, sort_keys=True) + "\n")
        atomic_write_text(
            self.next_action_file,
            json.dumps(state.next_recommended_action, indent=2, sort_keys=True) + "\n",
        )

    def run_scan_and_safe_fix(self) -> dict[str, Any]:
        """Reset working copy, apply Migrator `SAFE_AUTO` fixes, and replay logged manual interventions."""
        state = self.load_state()
        ws = WorkspaceManager(state.config)
        ledger = ManualInterventionLedger(ws)

        pre_report, fix_res, post_report, replayed = run_fresh_working_copy_scan_and_safe_fix(ws, ledger)

        # Refresh roster after SAFE_AUTO fixes (e.g. merged dependency remaps in __manifest__.py)
        roster = build_module_roster(
            ws.working_dir,
            community_path=state.config.env.community_path,
            enterprise_path=state.config.env.enterprise_path,
            target_version=state.config.env.to_version,
        )
        state.roster = roster.to_dict()
        for name, new_st in self._initial_module_statuses(roster).items():
            if state.module_statuses.get(name) != ModuleCampaignStatus.VERIFIED_INSTALLED.value:
                state.module_statuses[name] = new_st

        state.working_tree_sha256 = ws.compute_working_tree_digest()
        state.status = CampaignStatus.READY_FOR_INSTALL
        state.stopping_reason = ""
        state.next_recommended_action = {
            "action": "run_install",
            "safe_fixes_applied": fix_res["accounting"]["patches_applied"],
            "active_findings_remaining": post_report.summary.get("total_active", 0),
        }
        self.save_state(state)
        return {
            "pre_fix_summary": pre_report.summary,
            "fix_accounting": fix_res["accounting"],
            "post_fix_summary": post_report.summary,
            "replayed_manual_interventions": replayed,
            "working_tree_sha256": state.working_tree_sha256,
        }

    def run_install_iteration(self, keep_db: bool = False) -> IterationRecord:
        """Execute a fresh Odoo 19 installation iteration across all installable waves."""
        state = self.load_state()
        ws = WorkspaceManager(state.config)
        ws.verify_customer_integrity()
        if not ws.is_working_git_clean():
            raise PermissionError(
                "Working copy has uncommitted modifications outside FixEngine or ManualInterventionLedger. "
                "Undocumented edits are prohibited."
            )

        next_iter = state.current_iteration + 1
        if next_iter > state.config.env.max_iterations:
            state.status = CampaignStatus.STOPPED_MAX_ITERATIONS
            state.stopping_reason = f"Reached max_iterations ({state.config.env.max_iterations})."
            state.next_recommended_action = {"action": "stop", "reason": state.stopping_reason}
            self.save_state(state)
            raise RuntimeError(state.stopping_reason)

        latest_report_path = self.campaign_dir / "latest_static_report.json"
        if not latest_report_path.is_file():
            self.run_scan_and_safe_fix()
            state = self.load_state()

        post_report = MigrationReport.from_dict(read_json_report(latest_report_path))
        ledger = ManualInterventionLedger(ws)

        # Check no-progress gate against previous iteration before launching Odoo
        if state.iterations:
            prev = state.iterations[-1]
            if (
                prev.working_tree_sha256 == ws.compute_working_tree_digest()
                and prev.rule_set_fingerprint == post_report.rule_set_fingerprint
            ):
                state.status = CampaignStatus.STOPPED_NO_PROGRESS
                state.stopping_reason = (
                    f"No change in working copy SHA-256 ({prev.working_tree_sha256[:12]}) or "
                    f"rule_set_fingerprint since iteration {prev.iteration}."
                )
                state.next_recommended_action = {"action": "stop", "reason": state.stopping_reason}
                self.save_state(state)
                return prev

        state.current_iteration = next_iter
        iter_dir = self.campaign_dir / "iterations" / f"iter_{next_iter:02d}"
        iter_dir.mkdir(parents=True, exist_ok=True)

        db_mgr = DisposableDbManager(self.campaign_dir, state.config.env, runner=self._psql_runner)
        harness = OdooRuntimeHarness(state.config, db_mgr, process_runner=self._odoo_process_runner)

        waves: list[list[str]] = state.roster.get("installable_waves", [])
        all_target_modules = [m for w in waves for m in w]

        attempts: list[OdooInstallAttemptResult] = []
        test_attempts: list[OdooTestAttemptResult] = []
        verified_set: set[str] = set()
        failed_set: set[str] = set()
        all_classified: list[ClassifiedFailure] = []
        mod_test_statuses: dict[str, str] = {
            name: str(ModuleTestValidationStatus.TESTS_NOT_RUN.value)
            for name in state.roster.get("modules", {})
        }
        total_tests_run = 0
        at_install_tests_run = 0
        post_install_tests_run = 0
        total_test_failures = 0
        total_test_errors = 0
        failed_test_modules: list[str] = []
        tests_not_run_modules: list[str] = []

        if all_target_modules:
            # Stage 3 & 4: Fresh installation on FIRST disposable database (without demo data)
            batch_attempt = harness.run_install_attempt(
                iteration=next_iter,
                modules=all_target_modules,
                log_dir=iter_dir,
                suffix="all",
                keep_db=keep_db,
                log_error_checker=log_has_module_errors,
            )
            attempts.append(batch_attempt)
            verified_set.update(batch_attempt.verified_installed)

            for mod in batch_attempt.verified_installed:
                mod_test_statuses[mod] = str(ModuleTestValidationStatus.INSTALLATION_PASSED.value)

            for mod in batch_attempt.failed_modules:
                failed_set.add(mod)

            events = parse_odoo_install_log(
                batch_attempt.log_path,
                custom_modules=all_target_modules,
                working_addons_dir=ws.working_dir,
                community_path=state.config.env.community_path,
                enterprise_path=state.config.env.enterprise_path,
            )
            for ev in events:
                cf = classify_runtime_failure(ev, post_report)
                if cf.category is FailureClassificationCategory.STATIC_DETECTION_GAP:
                    scaffold_candidate_incident(
                        cf,
                        campaign_dir=self.campaign_dir,
                        working_addons_dir=ws.working_dir,
                        source_version=state.config.env.from_version,
                        target_version=state.config.env.to_version,
                    )
                all_classified.append(cf)

            # Stage 5: Odoo Module Test Validation on SECOND fresh disposable database (with demo data & tests enabled)
            if not failed_set:
                roster_mods = state.roster.get("modules", {})
                mods_with_tests = {
                    m for m in all_target_modules if roster_mods.get(m, {}).get("has_tests", False)
                }
                test_attempt, test_summary = harness.run_test_attempt(
                    iteration=next_iter,
                    modules=all_target_modules,
                    log_dir=iter_dir,
                    modules_with_discovered_tests=mods_with_tests,
                    suffix="test",
                    keep_db=keep_db,
                )
                test_attempts.append(test_attempt)
                for mod, tst in test_attempt.module_test_statuses.items():
                    mod_test_statuses[mod] = tst
                total_tests_run = test_attempt.total_tests_run
                at_install_tests_run = test_attempt.at_install_tests_run
                post_install_tests_run = test_attempt.post_install_tests_run
                total_test_failures = test_attempt.total_failures
                total_test_errors = test_attempt.total_errors
                failed_test_modules = list(test_attempt.failed_test_modules)
                tests_not_run_modules = list(test_attempt.tests_not_run_modules)

                for ev in test_summary.failure_events:
                    cf = classify_runtime_failure(ev, post_report)
                    if cf.category is FailureClassificationCategory.STATIC_DETECTION_GAP:
                        scaffold_candidate_incident(
                            cf,
                            campaign_dir=self.campaign_dir,
                            working_addons_dir=ws.working_dir,
                            source_version=state.config.env.from_version,
                            target_version=state.config.env.to_version,
                        )
                    all_classified.append(cf)

        for mod in all_target_modules:
            if mod in verified_set:
                state.module_statuses[mod] = str(ModuleCampaignStatus.VERIFIED_INSTALLED.value)
            else:
                state.module_statuses[mod] = str(ModuleCampaignStatus.FAILED_INSTALL.value)
        state.module_test_statuses = dict(mod_test_statuses)

        iter_sigs = sorted({cf.event.failure_signature for cf in all_classified})
        safe_applied = sum(
            1 for r in post_report.fix_results if r.get("status") == "applied"
        )
        iter_rec = IterationRecord(
            iteration=next_iter,
            working_tree_sha256=ws.compute_working_tree_digest(),
            rule_set_fingerprint=post_report.rule_set_fingerprint,
            static_findings_total=post_report.summary.get("total_active", 0),
            safe_fixes_applied=safe_applied,
            manual_interventions_replayed=len(ledger.load_records()),
            install_attempts=[a.to_dict() for a in attempts],
            test_attempts=[t.to_dict() for t in test_attempts],
            verified_installed_modules=sorted(verified_set),
            failed_modules=sorted(failed_set),
            module_test_statuses=dict(mod_test_statuses),
            total_tests_run=total_tests_run,
            at_install_tests_run=at_install_tests_run,
            post_install_tests_run=post_install_tests_run,
            total_test_failures=total_test_failures,
            total_test_errors=total_test_errors,
            failed_test_modules=sorted(failed_test_modules),
            tests_not_run_modules=sorted(tests_not_run_modules),
            classified_failures=[c.to_dict() for c in all_classified],
            failure_signatures=iter_sigs,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

        prev_sigs = set(state.iterations[-1].failure_signatures) if state.iterations else set()
        state.iterations.append(iter_rec)
        ws.verify_customer_integrity()

        # Update installation_outcome on traceability_links only when verified by actual subsequent execution
        for link in state.traceability_links:
            target_mod = link.module or (all_target_modules[0] if len(all_target_modules) == 1 else "")
            if link.failure_signature and link.failure_signature in iter_sigs:
                link.installation_outcome = f"recurring_failure_iter_{next_iter}"
            elif target_mod and target_mod in verified_set:
                tst = mod_test_statuses.get(target_mod, "")
                if tst in {
                    ModuleTestValidationStatus.MODULE_TESTS_PASSED.value,
                    ModuleTestValidationStatus.NO_TESTS_FOUND.value,
                }:
                    link.installation_outcome = f"verified_installed_and_tests_passed_iter_{next_iter}"
                elif tst == ModuleTestValidationStatus.MODULE_TESTS_FAILED.value:
                    link.installation_outcome = f"installed_but_module_tests_failed_iter_{next_iter}"
                else:
                    link.installation_outcome = f"installed_tests_not_run_iter_{next_iter}"
            elif target_mod and target_mod in failed_set:
                link.installation_outcome = f"failed_install_iter_{next_iter}"

        self._evaluate_stopping_or_next_action(
            state=state,
            iter_rec=iter_rec,
            all_target_modules=all_target_modules,
            all_classified=all_classified,
            prev_sigs=prev_sigs,
        )
        self.save_state(state)
        return iter_rec

    def _evaluate_stopping_or_next_action(
        self,
        state: CampaignState,
        iter_rec: IterationRecord,
        all_target_modules: list[str],
        all_classified: list[ClassifiedFailure],
        prev_sigs: set[str],
    ) -> None:
        blocked_deps = state.roster.get("blocked_missing_deps", {})
        if (
            not iter_rec.failed_modules
            and not iter_rec.failed_test_modules
            and not iter_rec.tests_not_run_modules
            and not blocked_deps
            and all_target_modules
        ):
            state.status = CampaignStatus.COMPLETED_SUCCESS
            state.stopping_reason = (
                f"All {len(all_target_modules)} installable custom module(s) verified installed "
                f"and module test validation completed ({iter_rec.total_tests_run} test(s) executed) "
                f"in Odoo {state.config.env.to_version}."
            )
            state.next_recommended_action = {"action": "complete", "reason": state.stopping_reason}
            return

        if not iter_rec.failed_modules and blocked_deps:
            state.status = CampaignStatus.STOPPED_DEPENDENCY_BLOCKER
            state.stopping_reason = f"Modules blocked by missing dependencies: {blocked_deps}"
            state.next_recommended_action = {"action": "stop", "reason": state.stopping_reason}
            return

        if (
            not iter_rec.failed_modules
            and iter_rec.tests_not_run_modules
            and not all_classified
        ):
            state.status = CampaignStatus.STOPPED_EXTERNAL_OR_RUNTIME_BLOCKER
            state.stopping_reason = (
                f"Module test validation failed to execute discovered tests for: "
                f"{', '.join(iter_rec.tests_not_run_modules)}."
            )
            state.next_recommended_action = {
                "action": "stop",
                "reason": state.stopping_reason,
                "tests_not_run_modules": iter_rec.tests_not_run_modules,
            }
            return

        repeated_sigs = sorted(set(iter_rec.failure_signatures) & prev_sigs)
        if repeated_sigs:
            state.status = CampaignStatus.STOPPED_REPEATED_FAILURE_SIGNATURE
            state.stopping_reason = (
                f"Repeated failure signature(s) across consecutive iterations: {', '.join(repeated_sigs)}"
            )
            state.next_recommended_action = {
                "action": "stop",
                "reason": state.stopping_reason,
                "repeated_signatures": repeated_sigs,
            }
            return

        categories = {c.category for c in all_classified}
        if FailureClassificationCategory.STATIC_DETECTION_GAP in categories:
            gaps = [
                c.to_dict()
                for c in all_classified
                if c.category is FailureClassificationCategory.STATIC_DETECTION_GAP
            ]
            state.status = CampaignStatus.AWAITING_AGENT_ACTION
            state.next_recommended_action = {
                "action": "improve_migrator_rule",
                "instructions": (
                    "Create persistent incident fixture, implement generic scanner/evaluator/rule, "
                    "run pytest quality gates, then execute 'odoo-migrator campaign verify-improvement'."
                ),
                "gaps": gaps,
            }
            return

        if FailureClassificationCategory.COVERED_MANUAL_FINDING in categories:
            manuals = [
                c.to_dict()
                for c in all_classified
                if c.category is FailureClassificationCategory.COVERED_MANUAL_FINDING
            ]
            state.status = CampaignStatus.AWAITING_AGENT_ACTION
            state.next_recommended_action = {
                "action": "apply_manual_intervention_or_escalate",
                "instructions": (
                    "Failure maps to a detected MANUAL finding. If unblocking is mechanical/clear, "
                    "record via 'odoo-migrator campaign apply-manual-intervention' and rerun. "
                    "If it requires a business decision, stop and ask the user."
                ),
                "manual_failures": manuals,
            }
            return

        if FailureClassificationCategory.AMBIGUOUS_BUSINESS_DECISION in categories:
            state.status = CampaignStatus.STOPPED_AMBIGUOUS_BUSINESS_DECISION
            state.stopping_reason = "Encountered ambiguous business/domain model decision requiring user input."
            state.next_recommended_action = {
                "action": "stop",
                "reason": state.stopping_reason,
                "failures": [c.to_dict() for c in all_classified],
            }
            return

        state.status = CampaignStatus.STOPPED_EXTERNAL_OR_RUNTIME_BLOCKER
        state.stopping_reason = "Encountered runtime or external environment blocker not solvable statically."
        state.next_recommended_action = {
            "action": "stop",
            "reason": state.stopping_reason,
            "failures": [c.to_dict() for c in all_classified],
        }

    def record_verified_improvement(
        self,
        rule_id: str,
        incident_id: str,
        failure_signature: str = "",
        module: str = "",
        change_kind: str = "new_rule",
        regression_tests: list[str] | None = None,
    ) -> ImprovementVerificationResult:
        state = self.load_state()
        ws = WorkspaceManager(state.config)
        ledger = ManualInterventionLedger(ws)

        res = verify_migrator_improvement(ws, ledger, rule_id=rule_id, incident_id=incident_id)
        if res.passed:
            rule_def = get_starter_rule_registry().get(rule_id)
            ver_app = (
                f"{rule_def.from_min}..{rule_def.from_max} -> {rule_def.to_min}..{rule_def.to_max} "
                f"(packs: {', '.join(rule_def.packs)})"
                if rule_def is not None
                else f"{state.config.env.from_version}->{state.config.env.to_version}"
            )
            norm_kind = "modified_rule" if change_kind == "modified_rule" else "new_rule"
            state.traceability_links.append(
                TraceabilityLink(
                    failure_signature=failure_signature,
                    module=module,
                    incident_id=incident_id,
                    rule_id=rule_id,
                    fix_policy=res.fix_policy,
                    verified_on_fresh_copy=True,
                    verified_at=datetime.now(timezone.utc).isoformat(),
                    change_kind=norm_kind,
                    regression_tests=list(regression_tests or []),
                    version_applicability=ver_app,
                    installation_outcome="pending_next_install_iteration",
                )
            )
            state.working_tree_sha256 = res.working_tree_sha256
            state.status = CampaignStatus.READY_FOR_INSTALL
            state.stopping_reason = ""
            state.next_recommended_action = {
                "action": "run_install" if res.fix_policy == "safe_auto" else "apply_manual_intervention_or_run",
                "rule_id": rule_id,
                "incident_id": incident_id,
            }
            self.save_state(state)
        return res

    def apply_manual_intervention(
        self,
        finding_fingerprint: str,
        rationale: str,
        target_snippet: str,
        replacement_snippet: str,
    ) -> ManualInterventionRecord:
        state = self.load_state()
        ws = WorkspaceManager(state.config)
        ledger = ManualInterventionLedger(ws)

        report_path = self.campaign_dir / "latest_static_report.json"
        if not report_path.is_file():
            raise FileNotFoundError(
                "No static report found. Run 'odoo-migrator campaign scan-and-fix' before applying manual interventions."
            )
        report = MigrationReport.from_dict(read_json_report(report_path))
        rec = ledger.apply_and_record(
            report=report,
            finding_fingerprint=finding_fingerprint,
            rationale=rationale,
            target_snippet=target_snippet,
            replacement_snippet=replacement_snippet,
        )
        state.working_tree_sha256 = ws.compute_working_tree_digest()
        state.status = CampaignStatus.READY_FOR_INSTALL
        state.stopping_reason = ""
        state.next_recommended_action = {
            "action": "run_install",
            "last_manual_intervention": rec.intervention_id,
        }
        self.save_state(state)
        return rec

    def record_regression_suite_result(
        self,
        passed: bool,
        command: str = "",
        summary: str = "",
        exit_code: int = 0,
    ) -> dict[str, Any]:
        """Persist actual Migrator regression test execution result into `campaign_state.json`."""
        state = self.load_state()
        latest_fp = state.iterations[-1].rule_set_fingerprint if state.iterations else ""
        rec = {
            "passed": bool(passed),
            "exit_code": int(exit_code),
            "command": command,
            "summary": summary,
            "rule_set_fingerprint": latest_fp,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        state.regression_suite_result = rec
        self.save_state(state)
        return rec

    def record_git_metadata(
        self,
        branch_name: str = "",
        head_commit: str = "",
        base_ref: str = "main",
        pr_url: str = "",
        ci_status: str = "",
        branch_audit: dict[str, Any] | None = None,
        merge_evaluation: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist Git branch, commit, PR, CI, and merge-readiness evaluation into `campaign_state.json`."""
        state = self.load_state()
        meta = dict(state.git_metadata)
        if branch_name:
            meta["branch_name"] = branch_name
        if head_commit:
            meta["head_commit"] = head_commit
        if base_ref:
            meta["base_ref"] = base_ref
        if pr_url:
            meta["pr_url"] = pr_url
        if ci_status:
            meta["ci_status"] = ci_status
        if branch_audit is not None:
            meta["branch_audit"] = branch_audit
        if merge_evaluation is not None:
            meta["merge_evaluation"] = merge_evaluation
        meta["updated_at"] = datetime.now(timezone.utc).isoformat()
        state.git_metadata = meta
        self.save_state(state)
        return meta

    def run_campaign(self, keep_db: bool = False) -> CampaignState:
        """Execute the autonomous campaign loop until completion, stopping condition, or agent escalation."""
        state = self.load_state()
        terminal_statuses = {
            CampaignStatus.COMPLETED_SUCCESS,
            CampaignStatus.STOPPED_AMBIGUOUS_BUSINESS_DECISION,
            CampaignStatus.STOPPED_EXTERNAL_OR_RUNTIME_BLOCKER,
            CampaignStatus.STOPPED_REPEATED_FAILURE_SIGNATURE,
            CampaignStatus.STOPPED_NO_PROGRESS,
            CampaignStatus.STOPPED_MAX_ITERATIONS,
            CampaignStatus.STOPPED_DEPENDENCY_BLOCKER,
        }
        if state.status in terminal_statuses:
            return state

        for _ in range(state.config.env.max_iterations):
            self.run_scan_and_safe_fix()
            self.run_install_iteration(keep_db=keep_db)
            state = self.load_state()
            if state.status in terminal_statuses or state.status is CampaignStatus.AWAITING_AGENT_ACTION:
                break
        return state
