# Project State

Current phase: 5
Current step: Complete
Status: COMPLETED

Previous gate: PHASE_4_PASS

## Completed steps

### Phase 5: Safe Fixers (PASSED)
- [x] Step 1: Structured patch model with `SourceEdit`, non-overlapping slice validations, `compute_source_digest`, in-memory patch trial, and postcondition validators (`src/odoo_migrator/fixers/models.py`).
- [x] Step 2: Fixer registry and strict eligibility validation enforcing `SAFE_FIX_ALLOWLIST` (`XML18-VIEW-TREE-LIST-001` only) and rejecting semantic, manual, or forbidden rules (`src/odoo_migrator/fixers/registry.py`).
- [x] Step 3: Source-preserving view architecture `<tree>` -> `<list>` rewriter preserving comments, attribute formatting, and whitespace (`src/odoo_migrator/fixers/rewriters/xml_tree_list.py`).
- [x] Step 4: Contextual proposal mode (`odoo-migrator fix --propose`) generating structured diffs without writing to disk.
- [x] Step 5: Explicit rejection of forbidden categories (security, accounting, HR, stock valuation, data migration, semantic logic).
- [x] Step 6: Atomic transactional file writing (`atomic_write_text` in same filesystem directory, fsync, `os.replace`, permission preservation) and postcondition schema validation (`src/odoo_migrator/fixers/atomic.py`).
- [x] Step 7: Git clean working tree enforcement (`check_git_clean`), `--allow-dirty` support, optional `--backup-dir`, and permanent read-only reference source tree protection (`src/odoo_migrator/fixers/git.py`).
- [x] Step 8: Strict idempotence validation (`apply` on already-fixed content returns `SKIPPED_ALREADY_FIXED` with 0 byte mutations).
- [x] Step 9: Discrete finding-to-fix accounting (`FixAccounting` tracking detected, proposed, applied, validated, rejected patches, and modified files).
- [x] Step 10: Rescan verification eliminating regex-disappearance heuristics (`_verify_rescan_cleared`).
- [x] Step 11: Full CLI integration (`odoo-migrator fix --safe/--propose`) with rich status reporting and accounting tables (`src/odoo_migrator/cli.py`).

### Phase 4: Rule Engine and Rule Packs (PASSED)
- [x] Step 1: Rule registry schema with immutable rule metadata, typed evidence requirements, and lifecycle tracking (`src/odoo_migrator/rules/registry.py`).
- [x] Step 2: Deterministic pack composition and known-pack validation (`src/odoo_migrator/rules/packs.py`).
- [x] Step 3: TargetSourceIndex-backed evidence resolvers implementing UNKNOWN != ABSENT inheritance certainty (`src/odoo_migrator/rules/evaluation.py`).
- [x] Step 4: Strict evaluator binding validation without eval or dynamic imports (`EvaluatorRegistry`).
- [x] Step 5: Explicit scope policy preventing non-runtime and UNKNOWN observations from silently becoming confirmed runtime blockers (`src/odoo_migrator/rules/scope.py`).
- [x] Step 6: Typed source evidence mapping (python_ast -> AST, xml_lxml -> XML, manifest -> MANIFEST, javascript_syntax -> ASSET) and target evidence/context preservation in Finding (`src/odoo_migrator/rules/engine.py`).
- [x] Step 7: Incident domain schema and explicit promotion lifecycle enforcing candidate_generic gate (`src/odoo_migrator/incidents/`).
- [x] Step 8: Hardened target index absence-certainty model with typed `IndexCoverage` and module diagnostic verification (`src/odoo_migrator/target_index/`).
- [x] Step 9: Scope-aware confidence calibration (UNKNOWN scope cannot remain HIGH confidence, downgraded to LOW; cannot become confirmed runtime blocker).
- [x] Step 10: Target source provenance hardening requiring both Community and Enterprise roots for `is_complete_target=True`.
- [x] Step 11: Deterministic identity extraction helpers (`extract_model_identity`, `extract_field_identity`, etc.) with precedence (evaluator context > data > context) and conflict rejection.
- [x] Step 12: Real Phase 3 scanner to RuleEngine integration testing.
- [x] Step 13: Modular test suite split across responsibility boundaries (73 rules unit tests, 149 total test suite passing).
- [x] Step 14: Starter verified migration rules (12 rules across Python, XML, Manifest, JS) backed by local Odoo 19 target source evidence, reconciled packs and IDs, multi-item dependency findings, and dedicated fixtures (`src/odoo_migrator/rules/starter_rules.py`).
- [x] Step 15: Implemented `odoo-migrator explain RULE_ID` CLI command displaying full deterministic metadata table.
- [x] Step 16: Complete fixture suite (positive, negative, ambiguous) and comprehensive regression tests.
- [x] Step 17: Phase 4 plan reconciliation audit: historical pack assignment (16_to_17, 17_to_18, 18_to_19, target_19), discrete multi-manifest dependency findings, non-field XML element attrs/states coverage, typed TARGET_MODULE_ABSENT_CERTAIN evidence requirement, MAN19-VERSION-PREFIX-001 rule, and complete test suite.

### Phase 3: Structural Scanners (PASSED)
- [x] Step 1: Python AST structural scanner and explicit syntax diagnostics.
- [x] Step 2: Python syntax-failure behavior.
- [x] Step 3: Strict XML structural scanner.
- [x] Step 4: Inherited-view selector and parent-reference observations.
- [x] Step 5: Safe parsed-manifest structural observations.
- [x] Step 6: JS/TS conservative syntax observations.
- [x] Step 7: Description/vendor scope precedence.
- [x] Step 8: Deterministic typed observation model.
- [x] Step 9: Small positive/negative scanner fixtures.
- [x] Step 10: Phase-1-backed scanner orchestration and 50-module / 10,000-file performance fixture.

### Phase 1: Foundation and Safety Skeleton (PASSED)
- [x] Step 1: Create project (`pyproject.toml`, package skeleton, CLI entrypoint, test runner)
- [x] Step 2: Add project state files (`PROJECT_STATE.md`, `DECISIONS.md`, `KNOWN_LIMITATIONS.md`, `CHANGELOG.md`)
- [x] Step 3: Implement enums and domain models
- [x] Step 4: Implement configuration
- [x] Step 5: Implement addon discovery
- [x] Step 6: Implement file scope classifier
- [x] Step 7: Implement manifest parser
- [x] Step 8: Implement deterministic report model
- [x] Step 9: Add offline enforcement test
- [x] Step 10: Add doctor command

### Phase 2: Local Odoo 19 Target Source Index (PASSED)
- [x] Step 1: Define index schema (`src/odoo_migrator/target_index/models.py`)
- [x] Step 2: Index modules (`src/odoo_migrator/target_index/manifest_indexer.py`)
- [x] Step 3: Index model declarations (`src/odoo_migrator/target_index/python_indexer.py`)
- [x] Step 4: Index field declarations (types, comodel, related, keyword arguments)
- [x] Step 5: Index methods and signatures (parameters, decorators)
- [x] Step 6: Index XML IDs (`src/odoo_migrator/target_index/xml_indexer.py`, strict XML only)
- [x] Step 7: Build direct view lookup (`get_view`, `get_view_parent`, `get_view_arch`)
- [x] Step 8: Index asset declarations (bundles, file patterns, owning modules)
- [x] Step 9: Cache (`src/odoo_migrator/target_index/cache.py`, Git HEAD when available, deterministic relevant-source content hashing fallback)
- [x] Step 10: Query API (`src/odoo_migrator/target_index/builder.py`, `TargetSourceIndex` with conservative inheritance resolution)
- [x] Step 11: `index` CLI command (`odoo-migrator index`)
- [x] Step 12: Golden target-source assertions (`@pytest.mark.odoo_source`, real Odoo 19 integration test)

## Current task

Phase 5 complete. Ready for Phase 5 verification and audit.

## Files currently modified

```text
src/odoo_migrator/fixers/
src/odoo_migrator/cli.py
src/odoo_migrator/domain/enums.py
src/odoo_migrator/rules/starter_rules.py
tests/fixtures/positive/xml_multi_tree_views.xml
tests/unit/fixers/
tests/unit/test_cli.py
PROJECT_STATE.md
DECISIONS.md
KNOWN_LIMITATIONS.md
```

## Current failing tests

```text
none
```

## Decisions made this session

- DEC-001: Clean implementation from scratch.
- DEC-002: Offline runtime guarantee.
- DEC-003: Preservation of duplicate module providers across roots, scanning all providers into index, and resolving canonical entries using explicit configured source priority with diagnostic emission.
- DEC-004: Observations are a separate, deterministic domain.
- DEC-005: Phase 3 scanners consume Phase 1 context; rules consume target index.
- DEC-006: Rule engine target evidence and conservative scope calibration (UNKNOWN scope cannot remain HIGH confidence; cannot become runtime blocker).
- DEC-007: Target index coverage provenance and absence certainty (IndexCoverage model; absence requires both Community + Enterprise roots).
- DEC-008: Incident promotion gate enforces candidate generic lifecycle.
- DEC-009: Deterministic evidence resolution precedence (eval context > data > context) and conflict rejection.
- DEC-010: Phase 4 Starter Migration Rules Derived Directly from Verified Plan and Target Evidence.
- DEC-011: Phase 4 Plan Reconciliation — Historical Pack Assignments, Multi-Item Manifest Dependencies, Non-Field XML Elements, and Target Version Rule.
- DEC-012: Phase 5 Initial Safe Fixer Allowlist & FixEngine Transaction Architecture.

## Blockers

- none

## Last completed command

```bash
.venv/bin/pytest
```

Result:

```text
173 passed in 28.00s
```

## Next exact step

Wait for user review of Phase 5. Do not start Phase 6.

## Phase gates

```text
PHASE_1_PASS
PHASE_2_PASS
PHASE_3_PASS
PHASE_4_PASS
PHASE_5_PASS
```
