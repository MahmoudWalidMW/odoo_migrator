"""Tests for Phase 7 regression corpus, incident metadata, and negative fixtures."""

import shutil
from pathlib import Path
import pytest

from odoo_migrator.config import Config, MigrationConfig, ProjectConfig, TargetConfig
from odoo_migrator.analysis import run_migration_scan
from odoo_migrator.fixers import FixEngine, FixStatus
from odoo_migrator.rules import build_starter_evaluator_registry, get_starter_rule_registry
from odoo_migrator.rules.engine import RuleEngine
from odoo_migrator.scanners import ScannerOrchestrator
from odoo_migrator.target_index.builder import TargetSourceIndex
from odoo_migrator.target_index.models import SourceOrigin, TargetIndexData, TargetModuleInfo
from tests.fixtures.incidents.schema import (
    CorpusCapability,
    IncidentMetadata,
    IncidentProvenance,
    validate_incident_metadata,
)


INCIDENTS_DIR = Path("tests/fixtures/incidents")
NEGATIVE_CORPUS_DIR = Path("tests/fixtures/negative_corpus")
MUTATION_SAFETY_DIR = Path("tests/fixtures/mutation_safety")


def _get_all_incident_dirs() -> list[Path]:
    return sorted([p for p in INCIDENTS_DIR.iterdir() if p.is_dir() and p.name != "__pycache__"])


def _get_all_negative_dirs() -> list[Path]:
    return sorted([p for p in NEGATIVE_CORPUS_DIR.iterdir() if p.is_dir() and p.name != "__pycache__"])


def _build_test_target_index() -> TargetSourceIndex:
    """Build a complete TargetSourceIndex containing common core modules."""
    modules = {
        "base": TargetModuleInfo("base", SourceOrigin.COMMUNITY, "base/__manifest__.py"),
        "web": TargetModuleInfo("web", SourceOrigin.COMMUNITY, "web/__manifest__.py"),
        "sale": TargetModuleInfo("sale", SourceOrigin.COMMUNITY, "sale/__manifest__.py"),
        "loyalty": TargetModuleInfo("loyalty", SourceOrigin.COMMUNITY, "loyalty/__manifest__.py"),
        "crm": TargetModuleInfo("crm", SourceOrigin.COMMUNITY, "crm/__manifest__.py"),
        "account": TargetModuleInfo("account", SourceOrigin.COMMUNITY, "account/__manifest__.py"),
        "stock": TargetModuleInfo("stock", SourceOrigin.COMMUNITY, "stock/__manifest__.py"),
    }
    data = TargetIndexData(modules=modules)
    idx = TargetSourceIndex(data)
    idx.metadata.is_complete_target = True
    return idx


def test_meta_incident_metadata_and_rule_id_integrity():
    """
    Mandatory audit: every incident fixture must have valid metadata,
    truthful provenance, existing before/after/error files, and any referenced rule ID
    must exist in the production RuleRegistry.
    """
    registry = get_starter_rule_registry()
    incident_dirs = _get_all_incident_dirs()
    assert len(incident_dirs) >= 8, f"Expected at least 8 incident fixtures, found {len(incident_dirs)}"

    for inc_dir in incident_dirs:
        meta_file = inc_dir / "metadata.toml"
        assert meta_file.exists(), f"Missing metadata.toml in {inc_dir}"

        meta = IncidentMetadata.from_toml_file(meta_file)
        assert meta.id == inc_dir.name
        assert meta.provenance in IncidentProvenance
        assert meta.capability in CorpusCapability
        assert (inc_dir / "before").is_dir(), f"Missing before/ in {inc_dir}"
        assert (inc_dir / "after").is_dir(), f"Missing after/ in {inc_dir}"
        assert (inc_dir / "error.txt").is_file(), f"Missing error.txt in {inc_dir}"

        # Strict validation: no orphan rule IDs; non-production capabilities cannot declare findings
        validate_incident_metadata(meta, registry)


def _get_production_rule_incident_dirs() -> list[Path]:
    res = []
    for p in _get_all_incident_dirs():
        meta = IncidentMetadata.from_toml_file(p / "metadata.toml")
        if meta.capability is CorpusCapability.PRODUCTION_RULE_REGRESSION:
            res.append(p)
    return res


@pytest.mark.parametrize("inc_dir", _get_production_rule_incident_dirs(), ids=lambda p: p.name)
def test_incident_corpus_scan_and_migration(inc_dir: Path, tmp_path: Path):
    """
    For production rule regressions:
    - Scanning before/ emits the expected rule findings
    - Scanning after/ emits 0 of those findings
    - Safe fixers (if expected) successfully migrate before/ to clean state
    """
    meta = IncidentMetadata.from_toml_file(inc_dir / "metadata.toml")
    target_idx = _build_test_target_index()

    # 1. Scan before/
    before_cfg = Config(
        project=ProjectConfig(addons_paths=[str(inc_dir / "before")]),
        migration=MigrationConfig(from_version=meta.source_version, to_version=meta.target_version),
        target=TargetConfig(),
    )
    report_before, _ = run_migration_scan(before_cfg, target_index=target_idx)
    detected_rule_ids = {f.rule_id for f in report_before.findings}

    for exp_rule in meta.expected_findings:
        assert exp_rule in detected_rule_ids, (
            f"Incident {meta.id} before/ expected finding '{exp_rule}', but got {detected_rule_ids}"
        )

    # 2. Scan after/
    after_cfg = Config(
        project=ProjectConfig(addons_paths=[str(inc_dir / "after")]),
        migration=MigrationConfig(from_version=meta.source_version, to_version=meta.target_version),
        target=TargetConfig(),
    )
    report_after, _ = run_migration_scan(after_cfg, target_index=target_idx)
    after_rule_ids = {f.rule_id for f in report_after.findings}

    for exp_rule in meta.expected_findings:
        assert exp_rule not in after_rule_ids, (
            f"Incident {meta.id} after/ still emitted finding '{exp_rule}'"
        )

    # 3. Safe fixer verification (if allowlisted safe fix)
    if meta.expected_safe_fix:
        work_dir = tmp_path / meta.id
        shutil.copytree(inc_dir / "before", work_dir)
        registry = get_starter_rule_registry()
        engine = FixEngine(rule_registry=registry)

        # Scan work_dir with absolute paths so FixEngine can modify files in-place
        orchestrator = ScannerOrchestrator()
        obs, _ = orchestrator.scan_path(work_dir, absolute_paths=True)
        rule_engine = RuleEngine(registry, evaluators=build_starter_evaluator_registry())
        findings = rule_engine.evaluate(obs, target_idx, source_version=meta.source_version, target_version=meta.target_version)

        results, accounting = engine.run(
            findings,
            safe=True,
            propose=False,
            allow_dirty=True,
        )
        applied = [r for r in results if r.status == FixStatus.APPLIED]
        assert len(applied) >= 1, f"Expected safe fix applied for {meta.id}, got {results}"
        assert accounting.patches_applied >= 1

        # Rescan must be clean of the expected rule
        obs_rescan, _ = orchestrator.scan_path(work_dir, absolute_paths=True)
        findings_rescan = rule_engine.evaluate(obs_rescan, target_idx, source_version=meta.source_version, target_version=meta.target_version)
        rescan_rids = {f.rule_id for f in findings_rescan}
        for exp_rule in meta.expected_findings:
            assert exp_rule not in rescan_rids, f"Rescan still emitted {exp_rule} after safe fix"
    else:
        from odoo_migrator.domain.enums import FixPolicy, FixRisk

        orchestrator = ScannerOrchestrator()
        obs_abs, _ = orchestrator.scan_path(inc_dir / "before", absolute_paths=True)
        registry = get_starter_rule_registry()
        rule_engine = RuleEngine(registry, evaluators=build_starter_evaluator_registry())
        abs_findings = rule_engine.evaluate(
            obs_abs, target_idx, source_version=meta.source_version, target_version=meta.target_version,
        )
        manual_findings = [
            f for f in abs_findings
            if f.fix_policy is not FixPolicy.SAFE_AUTO or f.fix_risk is not FixRisk.MECHANICAL
        ]
        if manual_findings:
            engine = FixEngine(rule_registry=registry, target_index=target_idx)
            results, accounting = engine.run(
                manual_findings,
                safe=False,
                propose=True,
                allow_dirty=True,
            )
            assert accounting.patches_proposed == 0
            for res in results:
                assert res.status in (FixStatus.SKIPPED_UNSAFE, FixStatus.SKIPPED_NOT_ALLOWLISTED)
                assert res.diff is None


def test_incident_006_xpath_settings_structural_scanner():
    """
    Actively verify inc_006_xpath_settings:
    - Structural XML scanner captures the xpath and view hierarchy observations
    - Emits zero false production rule findings
    """
    inc_dir = INCIDENTS_DIR / "inc_006_xpath_settings"
    meta = IncidentMetadata.from_toml_file(inc_dir / "metadata.toml")
    assert meta.capability is CorpusCapability.STRUCTURAL_SCANNER_REGRESSION

    xml_file = inc_dir / "before" / "views" / "settings_views.xml"
    content = xml_file.read_text(encoding="utf-8")
    from odoo_migrator.scanners.xml import XmlScanner
    obs = XmlScanner.scan_text(content, module="custom_settings", file="views/settings_views.xml")

    # Assert structural observations captured
    xpath_obs = [o for o in obs if o.kind == "XPATH"]
    assert len(xpath_obs) >= 1
    assert xpath_obs[0].data.get("selector") == "//div[@id='res_config_settings']"
    assert xpath_obs[0].data.get("position") == "inside"

    inherit_obs = [o for o in obs if o.kind == "VIEW_INHERIT_ID"]
    assert len(inherit_obs) >= 1
    assert inherit_obs[0].data.get("parent_xmlid") == "base.res_config_settings_view_form"

    # Assert no XML/XPATH production rule finding is emitted (candidate boundary preserved)
    cfg = Config(
        project=ProjectConfig(addons_paths=[str(inc_dir / "before")]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )
    report, _ = run_migration_scan(cfg, target_index=_build_test_target_index())
    xml_findings = [f for f in report.findings if f.rule_id.startswith("XML")]
    assert len(xml_findings) == 0


def test_incident_007_missing_xmlid_target_index_behavior():
    """
    Actively verify inc_007_missing_xmlid:
    - TargetSourceIndex resolves XML ID existence/absence deterministically
    - Emits zero XML/TARGET production rule findings (candidate boundary preserved)
    """
    inc_dir = INCIDENTS_DIR / "inc_007_missing_xmlid"
    meta = IncidentMetadata.from_toml_file(inc_dir / "metadata.toml")
    assert meta.capability is CorpusCapability.TARGET_INDEX_REGRESSION

    target_idx = _build_test_target_index()
    # XMLID 'account.invoice_form' is absent from target index
    assert target_idx.has_xmlid("account.invoice_form") is False

    # Scanning before/ produces zero XML/view production rule findings
    cfg = Config(
        project=ProjectConfig(addons_paths=[str(inc_dir / "before")]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )
    report, _ = run_migration_scan(cfg, target_index=target_idx)
    view_findings = [f for f in report.findings if f.rule_id.startswith("XML")]
    assert len(view_findings) == 0


def test_incident_008_batch_create_candidate_incident_boundary():
    """
    Actively verify inc_008_batch_create:
    - Promoted production rule PY19-CREATE-MODEL-MULTI-001 detects legacy single-dict create(self, vals)
    - Emits expected finding and supports safe fixer migration
    """
    inc_dir = INCIDENTS_DIR / "inc_008_batch_create"
    meta = IncidentMetadata.from_toml_file(inc_dir / "metadata.toml")
    assert meta.capability is CorpusCapability.PRODUCTION_RULE_REGRESSION
    assert meta.expected_findings == ("PY19-CREATE-MODEL-MULTI-001",)
    assert meta.expected_safe_fix is True

    # Verify python scanner observes the create method
    py_file = inc_dir / "before" / "models" / "sale_order.py"
    from odoo_migrator.scanners.python import PythonScanner
    obs = PythonScanner.scan_text(py_file.read_text(encoding="utf-8"), module="batch_mod", file="models/sale_order.py")
    funcs = [o for o in obs if o.kind == "FUNCTION" and o.data.get("name") == "create"]
    assert len(funcs) >= 1
    assert "vals" in funcs[0].data.get("parameters", [])

    # Scanning before/ produces PY19-CREATE-MODEL-MULTI-001
    cfg = Config(
        project=ProjectConfig(addons_paths=[str(inc_dir / "before")]),
        migration=MigrationConfig(from_version=16, to_version=19),
    )
    report, _ = run_migration_scan(cfg, target_index=_build_test_target_index())
    py_findings = [f for f in report.findings if f.rule_id == "PY19-CREATE-MODEL-MULTI-001"]
    assert len(py_findings) == 1


@pytest.mark.parametrize("neg_dir", _get_all_negative_dirs(), ids=lambda p: p.name)
def test_negative_corpus_zero_overreach(neg_dir: Path):
    """
    Verify the 8 mandatory negative overreach categories:
    - Scanning produces ZERO confirmed blockers and zero false findings
    - FixEngine generates zero mutations
    """
    cfg = Config(
        project=ProjectConfig(addons_paths=[str(neg_dir)]),
        migration=MigrationConfig(from_version=16, to_version=19),
        target=TargetConfig(),
    )
    report, _ = run_migration_scan(cfg)

    # Must produce 0 confirmed blockers and 0 safe fixes available
    summary = report.compute_summary()
    assert summary["confirmed_blockers"] == 0, f"Negative fixture {neg_dir.name} emitted confirmed blocker!"
    assert summary["safe_fixes_available"] == 0, f"Negative fixture {neg_dir.name} had safe fixes available!"

    # FixEngine proposal mode must generate 0 patches
    registry = get_starter_rule_registry()
    engine = FixEngine(rule_registry=registry)
    results, accounting = engine.run(
        report.findings,
        safe=False,
        propose=True,
        allow_dirty=True,
    )
    assert accounting.patches_proposed == 0, f"Negative fixture {neg_dir.name} proposed patches: {results}"
    assert accounting.patches_applied == 0


def test_mutation_safety_zero_edits(tmp_path: Path):
    """
    Verify that similar-looking but non-applicable code patterns are never mutated.
    Source bytes before == source bytes after.
    """
    fixtures = list(MUTATION_SAFETY_DIR.glob("*.*"))
    assert len(fixtures) >= 5, f"Expected at least 5 mutation safety fixtures, found {len(fixtures)}"

    registry = get_starter_rule_registry()
    engine = FixEngine(rule_registry=registry)

    for f in fixtures:
        work_file = tmp_path / f.name
        content_before = f.read_bytes()
        work_file.write_bytes(content_before)

        # Scan and evaluate
        orchestrator = ScannerOrchestrator()
        observations, _ = orchestrator.scan_path(tmp_path, absolute_paths=True)
        rule_engine = RuleEngine(registry, evaluators=build_starter_evaluator_registry())
        findings = rule_engine.evaluate(observations, None, source_version=16, target_version=19)

        results, accounting = engine.run(
            findings,
            safe=True,
            propose=False,
            allow_dirty=True,
        )
        assert accounting.patches_applied == 0, f"Mutation safety fixture {f.name} was mutated: {results}"
        content_after = work_file.read_bytes()
        assert content_before == content_after, f"Source bytes mutated for {f.name}!"
