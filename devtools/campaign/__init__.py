"""Autonomous Migration Campaign Runner (Fresh Odoo Installation Harness).

Strictly external to the offline static Migrator Core.
"""

from .cli import main
from .classifier import (
    ClassifiedFailure,
    FailureClassificationCategory,
    classify_runtime_failure,
    scaffold_candidate_incident,
)
from .config import (
    CampaignConfig,
    CampaignEnvironmentConfig,
    OdooVersionEnvironment,
    load_campaign_env,
    save_campaign_env,
)
from .dashboard import create_campaign_dashboard_app, launch_campaign_dashboard
from .db_manager import (
    DisposableDbManager,
    assert_disposable_db_name,
    format_disposable_db_name,
)
from .git_isolation import (
    audit_campaign_branch,
    derive_campaign_branch_name,
    evaluate_ready_for_merge,
    prepare_campaign_worktree,
)
from .governor import (
    CampaignGovernor,
    CampaignState,
    CampaignStatus,
    IterationRecord,
    ModuleCampaignStatus,
    TraceabilityLink,
    derive_campaign_id,
)
from .interventions import ManualInterventionLedger, ManualInterventionRecord
from .log_parser import (
    ModuleTestExecutionRecord,
    OdooTestLogSummary,
    RuntimeFailureEvent,
    log_has_module_errors,
    parse_odoo_install_log,
    parse_odoo_test_log,
)
from .odoo_harness import (
    ModuleTestValidationStatus,
    OdooInstallAttemptResult,
    OdooRuntimeHarness,
    OdooTestAttemptResult,
    build_odoo_install_command,
    build_odoo_test_command,
)
from .reporting import build_campaign_final_report, write_campaign_reports
from .roster import ModuleRoster, RosterModule, build_module_roster
from .verifier import (
    ImprovementVerificationResult,
    run_fresh_working_copy_scan_and_safe_fix,
    verify_migrator_improvement,
)
from .workspace import (
    FatalSourceIntegrityError,
    WorkspaceManager,
    compute_directory_manifest,
)

__all__ = [
    "CampaignConfig",
    "CampaignEnvironmentConfig",
    "CampaignGovernor",
    "CampaignState",
    "CampaignStatus",
    "ClassifiedFailure",
    "DisposableDbManager",
    "FailureClassificationCategory",
    "FatalSourceIntegrityError",
    "ImprovementVerificationResult",
    "IterationRecord",
    "ManualInterventionLedger",
    "ManualInterventionRecord",
    "ModuleCampaignStatus",
    "ModuleRoster",
    "ModuleTestExecutionRecord",
    "ModuleTestValidationStatus",
    "OdooInstallAttemptResult",
    "OdooRuntimeHarness",
    "OdooTestAttemptResult",
    "OdooTestLogSummary",
    "OdooVersionEnvironment",
    "RosterModule",
    "RuntimeFailureEvent",
    "TraceabilityLink",
    "WorkspaceManager",
    "assert_disposable_db_name",
    "audit_campaign_branch",
    "build_campaign_final_report",
    "build_module_roster",
    "build_odoo_install_command",
    "build_odoo_test_command",
    "classify_runtime_failure",
    "compute_directory_manifest",
    "create_campaign_dashboard_app",
    "derive_campaign_branch_name",
    "derive_campaign_id",
    "evaluate_ready_for_merge",
    "format_disposable_db_name",
    "launch_campaign_dashboard",
    "load_campaign_env",
    "log_has_module_errors",
    "main",
    "parse_odoo_install_log",
    "parse_odoo_test_log",
    "prepare_campaign_worktree",
    "run_fresh_working_copy_scan_and_safe_fix",
    "save_campaign_env",
    "scaffold_candidate_incident",
    "verify_migrator_improvement",
    "write_campaign_reports",
]
