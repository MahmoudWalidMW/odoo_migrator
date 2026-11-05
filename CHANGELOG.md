# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- Keep Python field `states=` migration manual: removing it alone loses conditional field behavior. Scans still report it, but safe fixes and proposals no longer generate a deletion patch.

## [0.1.0] - 2026-09-19

Release-ready candidate (unreleased / not published to PyPI or GitHub) of `odoo-migrator`, the deterministic offline migration assistant for Odoo custom addons (targeting Odoo 16 -> Odoo 19).

### Added
- **100% Offline Static Scanners**:
  - Python AST scanner for model declarations (`_name`, `_inherit`), fields, methods, decorators, and environment accesses.
  - Strict XML scanner (`lxml` with `recover=False`) for records, views, XPath selectors, field attributes, and QWeb templates.
  - Manifest parser and asset scanner tracking assets across bundles and directives.
  - JavaScript scanner detecting legacy OWL / web framework syntax.
- **Local Target Source Index (Odoo 19)**:
  - Indexed Community and Enterprise trees as local source of truth without executing code.
  - Model, field, method, and XML ID indexers with inheritance resolution.
  - Source tree fingerprinting (Git HEAD or deterministic content fallback hashing).
- **Rule Engine & Starter Rule Pack**:
  - 10 promoted starter rules across Python, XML, and manifest domains (`XML18-VIEW-TREE-LIST-001`, `PY16-FIELD-PARAM-SELECT-001`, `MAN19-DEP-MISSING-001`, `PY16-DECO-API-ONE-001`, `PY19-IMPORT-OSV-001`, `MAN19-VERSION-PREFIX-001`, etc.).
  - Two-stage evidence verification (source observation + target existence/absence assertion).
  - Version-bounded pack composition (`odoo16-to-19`, `odoo17-to-19`, `odoo18-to-19`).
- **Safe Automated Fixes**:
  - Atomic patch engine with directory-local staging and rollback.
  - Initial safe allowlist: `XML18-VIEW-TREE-LIST-001` (`<tree>` -> `<list>` in view architectures).
  - Proposal diff mode (`--propose`) and safe modification mode (`--safe`).
  - Git clean working tree verification (bypassed with explicit `--allow-dirty`).
  - Strict postcondition validation and rescan verification before writing.
- **Validation & Sandbox**:
  - Read-only Python, XML, and manifest syntax validation (`validate`).
  - Scratch-directory bytecode compilation sandbox ensuring zero `.pyc` files in user source trees.
  - Fix idempotence validation (`validate --idempotence`).
- **Deterministic Reporting & Baselines**:
  - 9-group single-assignment report partition with confirmed blocker dominance.
  - Semantic finding fingerprints independent of line numbers or absolute paths.
  - Baseline management (`baseline create` / `scan --baseline`) with mandatory justification for blockers.
  - Machine-readable JSON report (`schema_version = 1`) and rich console tables.
- **8 Unified CLI Commands**:
  - `doctor`, `index`, `scan`, `fix`, `validate`, `report`, `explain`, `baseline`.
  - Canonical exit code policy (0=success/clean, 1=review, 2=blocker, 3=config/environment error, 4=validation failure).
- **Regression Corpus & Hardening**:
  - 8 real/synthetic incident fixtures with metadata validation and truthfulness verification.
  - 8 negative fixtures verifying zero false positives on valid Odoo patterns.
  - 5 mutation safety fixtures verifying zero unintended edits.
  - 2 benchmark addons (`clean_odoo19_addon` and `migrated_live_addon`) with golden reports.
  - Crash resistance matrix against malformed syntax, read-only paths, and invalid caches.
  - Clean wheel and sdist packaging verified through two-tier offline smoke tests.

### Local web workspace
- Added optional FastAPI/SQLite localhost app and bundled React/Chakra UI frontend.
- Added saved projects, resumable guided workflow, operation history, report import
  and compatible-scan comparison, validation and baseline management.
- Shared structured operation services between CLI and web; added repeatable
  `fix --file` and `fix --rule` filters and sequential per-file previews.
- Added stale-preview checks, distinct backups, and preflight Git checks before
  batch writes. Python field states remain manual-only.
