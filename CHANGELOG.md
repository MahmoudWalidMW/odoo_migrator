# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added - Phase 2: Local Odoo 19 Target Source Index
- Target source index data models and schema (`TargetIndexData`, `TargetModuleInfo`, `TargetModelInfo`, `TargetFieldInfo`, `TargetMethodInfo`, `TargetXmlIdInfo`, `TargetViewInfo`, `TargetAssetInfo`).
- Manifest and asset indexing across Community and Enterprise roots with duplicate detection and precedence.
- Python AST indexer for class models (`_name`, `_inherit`, `_inherits`), fields, and methods with parameter/decorator tracking without executing target Python code.
- Strict XML indexer using `lxml` (`recover=False`) for XML IDs, views, templates, menus, capturing direct `inherit_id` and architecture.
- Source tree fingerprinting: Git HEAD is the preferred fingerprint when the target source root is a Git repository; the non-Git fallback deterministically hashes index-relevant source content (`__manifest__.py`, `*.py`, `*.xml`) so that additions, deletions, renames, and content changes invalidate the fingerprint; deterministic cache management (`.odoo-migrator/cache/target-v19-index.json`).
- `TargetSourceIndex` query API with conservative inheritance resolution (`DIRECTLY_DECLARED`, `STATICALLY_INHERITED`, `UNKNOWN`).
- CLI command `odoo-migrator index` with summary reporting across modules, models, fields, methods, XML IDs, views, and assets.
- Integration tests asserting real local Odoo 19 Community and Enterprise source properties (`@pytest.mark.odoo_source`).

## [0.1.0] - Phase 1 Foundation

### Added
- Repository initialization and package metadata (`pyproject.toml`).
- Tracking files (`PROJECT_STATE.md`, `DECISIONS.md`, `KNOWN_LIMITATIONS.md`, `CHANGELOG.md`).
- Domain models and enumerations (`Impact`, `Confidence`, `Scope`, `FixRisk`, `FixPolicy`, `FindingStatus`, `EvidenceType`, `Finding`, `RuleDefinition`, `Evidence`, `PatchPlan`, `FixResult`, `ValidationResult`, `MigrationReport`).
- Deterministic finding fingerprint computation based on semantic identifiers, excluding timestamps and absolute paths.
- Configuration loader (`odoo-migrator.toml`) using Python 3.11 `tomllib` with strict enforcement against database or network sections.
- Module discovery across multiple addons paths with duplicate detection and diagnostic generation.
- File scope classifier (`runtime`, `test`, `demo`, `vendor`, `description`, `generated`, `unknown`) with runtime-referenced vendor tracking.
- Safe static manifest parser using Python AST without code execution.
- Deterministic JSON and console reporting with canonical sorting.
- Offline enforcement integration tests using socket-level monkeypatching.
- CLI entrypoint (`odoo-migrator`) with `doctor`, `scan`, `report`, and `explain` subcommands.
- Diagnostic `doctor` health check verifying Python runtime, dependencies (`lxml`, `libcst`), configurations, and offline readiness.
