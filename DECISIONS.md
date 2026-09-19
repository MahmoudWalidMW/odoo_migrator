# Architectural and Design Decisions

## Record Format
- **Date**: YYYY-MM-DD
- **Context**: Problem statement
- **Decision**: What was chosen
- **Consequences**: Trade-offs and impact

---

### DEC-001: Clean Implementation from Scratch
- **Date**: 2026-09-19
- **Context**: Need a reliable, deterministic Odoo migration analyzer to Odoo 19.
- **Decision**: Build from scratch based strictly on specifications in `odoo_migrator_v2_plan`. Do not reference or import from the old legacy migration script.
- **Consequences**: No contamination by false positives, project-specific workarounds, or contradictory mappings.

### DEC-002: Offline Runtime Guarantee
- **Date**: 2026-09-19
- **Context**: Normal tool usage must work offline and deterministically without external API or AI dependencies.
- **Decision**: No network calls allowed at runtime. Enforced by unit and integration tests with socket blockers.
- **Consequences**: Consistent, reproducible results regardless of internet access or API changes.

### DEC-003: Preservation of Duplicate Module Providers and Configurable Canonical Selection
- **Date**: 2026-09-19 (Revised)
- **Context**: In Phase 2 target source indexing, a module name may appear across multiple target source directories (e.g. Community, Enterprise, or multiple addons paths).
- **Decision**:
  1. The target index must NOT encode a hardcoded "Enterprise always wins" semantic truth.
  2. All duplicate module providers are fully preserved in `all_module_providers` and scanned into the index so that `model_providers`, `field_definitions`, `method_definitions`, and XML IDs retain definitions from all providers.
  3. Where a single canonical module entry is required (e.g. `index.get_module(name)`), selection is determined strictly by a documented, deterministic source-priority policy (by default, the order of configured source paths).
  4. A `DUPLICATE_TARGET_MODULE` diagnostic is always emitted whenever duplicate module definitions exist.
- **Consequences**: Complete preservation of target evidence across all source roots, elimination of hardcoded edition assumptions, and deterministic configurable resolution.

### DEC-004: Observations are a separate, deterministic domain
- **Date**: 2026-09-19
- **Context**: Phase 3 needs source facts without prematurely classifying migration consequences.
- **Decision**: Scanner output uses a typed `Observation` model with normalized relative file identity, span, scope, structured data, context, certainty, and scanner origin. It does not reuse `Finding`.
- **Consequences**: Rules can add migration semantics in Phase 4 without contaminating scanner behavior.

### DEC-005: Phase 3 scanners consume Phase 1 context; rules consume target index
- **Date**: 2026-09-19
- **Context**: Scanning needs canonical source classification but must not make target-version conclusions.
- **Decision**: Scanner orchestration uses Phase 1 discovery, safe manifests, and scope classification once per module. Phase 2 `TargetSourceIndex` remains a separate input to the future rule engine.
- **Consequences**: Scanner observations stay structural and deterministic without rebuilding or querying target source during source traversal.

### DEC-006: Rule Engine Target Evidence and Conservative Scope Calibration
- **Date**: 2026-09-19
- **Context**: Non-runtime (test/demo/vendor/description) and UNKNOWN scope observations could erroneously produce confirmed runtime blockers or high-confidence runtime findings.
- **Decision**: ScopePolicy calibrates findings:
  1. UNKNOWN scope observations cannot remain `Confidence.HIGH` runtime findings (downgraded to `Confidence.LOW`) and cannot produce confirmed runtime blockers (impact calibrated to `COMPATIBILITY`).
  2. Test/demo/vendor/description observations preserve factual evidence confidence where appropriate, but never imply runtime significance.
- **Consequences**: Conservative, noise-free rule execution that prevents false blocker alerts on uncertain or non-runtime code.

### DEC-007: Target Index Coverage Provenance and Absence Certainty
- **Date**: 2026-09-19
- **Context**: Proving that a model, field, or method was removed in the target Odoo version requires an asymmetry: presence can be proven on partial indices, but absence requires global completeness. Community-only roots cannot confirm global absence because removed features may have moved to Enterprise or vice versa.
- **Decision**:
  1. Typed `IndexCoverage` (`COMPLETE_FOR_QUERY`, `INCOMPLETE`, `UNKNOWN`) gates absence claims.
  2. `build_target_index` enforces that `is_complete_target=True` can only be set if BOTH Community and Enterprise roots exist on disk. Community-only indices force `is_complete_target=False`.
  3. Caches preserve `is_complete_target`, with backward compatibility defaulting old caches to `is_complete_target=False`.
  4. Absence resolvers return `UNKNOWN` whenever coverage is not `COMPLETE_FOR_QUERY` or syntax/read diagnostics exist.
- **Consequences**: Eliminates false positives from partial index runs while maintaining deterministic presence resolution.

### DEC-008: Incident Promotion Gate Enforces Candidate Generic Lifecycle
- **Date**: 2026-09-19
- **Context**: Custom project-specific migration incidents must not accidentally bypass review and be promoted directly into generic migration rules.
- **Decision**: `IncidentRecord.promote(rule_id)` strictly requires that `lifecycle == IncidentLifecycle.CANDIDATE_GENERIC`. Promotion directly from `PROJECT_SPECIFIC` raises `ValueError`. The transition must be explicitly initiated via `mark_candidate_generic()`.
- **Consequences**: Enforces a deliberate two-stage review before any project-specific pattern is promoted to a generic migration rule.

### DEC-009: Deterministic Evidence Resolution Precedence and Conflict Handling
- **Date**: 2026-09-19
- **Context**: Scanners populate structured observation data and context (e.g. `model_name`, `class_context_stack`, `view_xmlid`). Evidence resolvers must deterministically extract identity without heuristic ambiguity.
- **Decision**:
  1. Resolvers consume identity with strict precedence: Evaluator Context > Observation Data > Observation Context.
  2. If observation context specifies `model_certainty == "unknown"` (e.g., dynamic `_inherit`), absence and presence resolvers return `EvidenceState.UNKNOWN`.
  3. If conflicting non-empty identities exist between data and context, resolvers return `EvidenceState.UNKNOWN` with an explicit conflict diagnostic.
- **Consequences**: Real scanner observations integrate seamlessly and deterministically with the rule engine without silent misclassifications.

### DEC-010: Phase 4 Starter Migration Rules Derived Directly from Verified Plan and Target Evidence
- **Date**: 2026-09-19
- **Context**: Phase 4 requires a small, verified starter set of migration rules across Python, XML, Manifest, and JS without porting legacy script rules or inventing speculative replacements.
- **Decision**:
  1. Exactly 11 starter rules derived from Step 4 initial categories and verified against local Odoo 19 reference source:
     - `PY16-DECO-API-ONE-001`, `PY16-DECO-API-MULTI-001` (@api.one / @api.multi removal)
     - `PY19-HTTP-ROUTE-JSON-001` (@route(type='json') deprecation in 19.0)
     - `PY19-IMPORT-OSV-001` (odoo.osv import deprecation in 19.0)
     - `PY16-FIELD-PARAM-SELECT-001` (fields.* select= renamed to index=)
     - `XML18-VIEW-TREE-LIST-001` (<tree> root to <list> in view architecture)
     - `XML19-VIEW-ATTRS-001` (legacy attrs on fields to inline domain expressions)
     - `XML19-VIEW-STATES-001` (legacy states on fields to inline domain expressions)
     - `MAN19-DEP-MISSING-001` (manifest missing target dependency, gated by IndexCoverage completeness)
     - `JS19-LEGACY-DEFINE-001`, `JS19-LEGACY-REQUIRE-001` (legacy module system review, scoped away from vendor/description)
  2. Every rule is backed by dedicated positive, negative (minimum 2 for auto-candidates), and ambiguous fixtures on disk.
  3. Prohibited generic mappings (procurement.group, hr.contract, stock valuation, mobile/groups/users/taxes) are strictly avoided.
  4. Implemented `odoo-migrator explain RULE_ID` displaying full deterministic rule metadata.
- **Consequences**: Zero false positives on negative fixtures, strong certainty on findings, and full compliance with Phase 4 gate.

### DEC-011: Phase 4 Plan Reconciliation — Historical Pack Assignments, Multi-Item Manifest Dependencies, Non-Field XML Elements, and Target Version Rule
- **Date**: 2026-09-19
- **Context**: Strict audit against written specifications in `06_PHASE_4_RULE_ENGINE_AND_RULE_PACKS.md` revealed historical version misalignments, missing non-field XML element coverage, and a need for discrete multi-item dependency findings.
- **Decision**:
  1. Historical Pack & Rule ID Alignment: Odoo 17 transitions (`attrs`, `states`, `odoo.define`, `require`) assigned to `16_to_17` pack (`XML17-VIEW-ATTRS-001`, `XML17-VIEW-STATES-001`, `JS17-LEGACY-DEFINE-001`, `JS17-LEGACY-REQUIRE-001`); Odoo 18 `<tree>`->`<list>` assigned to `17_to_18` (`XML18-VIEW-TREE-LIST-001`).
  2. Multi-Item Dependency Finding Separation: Single `MANIFEST_DEPENDS` observation containing multiple missing modules emits discrete `Finding` instances with unique fingerprints (`MANIFEST_DEPENDS:1:<module>`) avoiding locator collisions via `RuleEvaluationResult.items`.
  3. Non-Field XML Element Coverage: `XmlScanner` emits `XML_ELEMENT` for non-field elements (e.g. `<button>`, `<group>`, `<page>`) bearing legacy `attrs`/`states`, evaluated by `_eval_legacy_attrs` and `_eval_legacy_states`.
  4. Typed Target Module Absence Contract: Added `TARGET_MODULE_PRESENT` and `TARGET_MODULE_ABSENT_CERTAIN` evidence requirements and resolvers, ensuring manifest dependencies check module existence rather than ORM models.
  5. Manifest Version Prefix Rule: Added `MAN19-VERSION-PREFIX-001` checking manifest version prefix against target version prefix (`19.0.`) as compatibility review.
- **Consequences**: 12 verified starter rules across Python, XML, Manifest, and JS adhering to exact plan specifications and passing full test suite.

### DEC-012: Promotion of XML18-VIEW-TREE-LIST-001 to SAFE_AUTO Fix Policy for Phase 5
- **Date**: 2026-09-19
- **Context**: Phase 5 Step 3 explicitly mandates safe automatic fixing of legacy XML view `<tree>` to `<list>` within view architectures (`ir.ui.view`).
- **Decision**:
  1. Promoted `XML18-VIEW-TREE-LIST-001` metadata `fix_policy` from `FixPolicy.MANUAL` to `FixPolicy.SAFE_AUTO` with risk `FixRisk.MECHANICAL`.
  2. All other 11 production rules remain `FixPolicy.MANUAL` (or forbidden from auto-fixing).
  3. The initial safe-fix allowlist strictly contains only `XML18-VIEW-TREE-LIST-001`.
- **Consequences**: Enables safe, mechanical, idempotent AST/tag replacement of view architecture `<tree>` nodes with strict precondition and postcondition validations.

### DEC-013: Phase 6 Report Group Partition and Safety Dominance
- **Date**: 2026-09-19
- **Context**: Reporting requires partitioning findings into 9 canonical categories without overlap or double-counting, while strictly ensuring safety dominance.
- **Decision**:
  1. Single-assignment classifier (`classify_finding_group`) prioritizes: Test-only, Demo-only, Vendor/Description, Confirmed Blockers, Safe Fixes Available, Behavior/Security Review, Deprecations, High-Confidence Review, Low-Confidence.
  2. Confirmed Blockers (`impact=BLOCKER`, `confidence=CONFIRMED`) strictly dominates Safe Fixes Available, ensuring no confirmed blocker can ever be masked as an automated safe fix.
  3. Safe Fixes Available strictly requires `FixPolicy.SAFE_AUTO`, `FixRisk.MECHANICAL`, and `rule_id in SAFE_FIX_ALLOWLIST` (`XML18-VIEW-TREE-LIST-001` only).
  4. Mathematical invariant guaranteed: sum of the 9 active groups strictly equals `total_active`.
- **Consequences**: Deterministic, single-assignment classification and unambiguous user reporting.

### DEC-014: Phase 6 Deterministic Fingerprinting Hierarchy
- **Date**: 2026-09-19
- **Context**: Baselines, reports, and audits require stable, deterministic fingerprints without environment or path contamination.
- **Decision**:
  1. `config_fingerprint`: sha256 of sorted canonical config keys affecting migration logic (`from_version`, `to_version`, `target.version`, `analysis.*`, `rules.*`), excluding local paths, log paths, or report destinations.
  2. `rule_set_fingerprint`: sha256 of active production rule definitions sorted deterministically by `rule_id`, hashing stable metadata fields (title, versions, packs, scopes, impact, confidence, fix policy, fix risk, evaluator_id). Excludes dynamic runtime calibrations.
  3. `target_index_fingerprint`: composite `${community_fp}:${enterprise_fp}` or `${community_fp}` accompanied by explicit `target_index_coverage` (`complete`, `community_only`, `unknown`).
- **Consequences**: High sensitivity to material rule or configuration changes without fragility against paths or runtime calibrations.

### DEC-015: Phase 6 Idempotence Validation Contract
- **Date**: 2026-09-19
- **Context**: CI/CD pipeline requires verifying that custom addons are already clean of safe-fixable patterns without mutating files or requiring Git clean status.
- **Decision**:
  1. `odoo-migrator validate --idempotence` runs `FixEngine.propose` against custom addons.
  2. 0 applicable safe patches -> exit code 0 (pass).
  3. >= 1 applicable safe patch -> exit code 4 (validation failure) with structured issues detailing applicable edits.
  4. Guarantees ZERO disk writes and does NOT require a clean Git working tree.
- **Consequences**: Safe, read-only idempotence verification suitable for pre-commit and CI workflows.

### DEC-016: Phase 6 Baseline Domain Architecture and Exit Code Policy
- **Date**: 2026-09-19
- **Context**: Need a stable mechanism to waive known legacy debt with accountability and deterministic tool exit codes.
- **Decision**:
  1. Mandatory non-empty `reason` required when waiving Blocker or High-confidence findings.
  2. Conservative compatibility enforcement: rejecting baseline on source/target version mismatch, config fingerprint mismatch, rule set fingerprint mismatch, duplicate entry, or empty reason on blocker. No `--force` bypass exists for loading; zero findings are waived, all detected findings remain active, and scan aborts with exit code 3 (`--force` exists solely on `baseline create` to overwrite existing files on disk).
  3. Strict duplicate custom module rejection with exit code 3 before scanning begins.
  4. Centralized exit codes: 0 (clean / below threshold), 1 (review findings meet/exceed threshold), 2 (confirmed blocker exists), 3 (tool/config/index/duplicate error), 4 (validation/idempotence failure).
  5. Strict `--fail-on` choices: `confirmed` (default: fails only on confirmed blockers -> exit 2), `high` (fails on confirmed blocker -> 2, or high/confirmed non-blockers -> 1), `review` (fails on confirmed blocker -> 2, or any active finding -> 1).
- **Consequences**: Standardized CI integration, audit-trailed waivers, and predictable exit semantics.
