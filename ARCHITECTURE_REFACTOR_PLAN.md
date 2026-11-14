# Odoo Migrator — Targeted Architecture, Safety & Quality-Gates Execution Plan

**Status:** Implementation-ready *aligned plan* — verified against checkout `d3fcc0eaa62bf6fc127cd7bf6e495e40e0b5e605` (`main`) during `PREFLIGHT-00` and updated under `PLAN-ALIGN-00`.  
**Basis:** `PROJECT_CONTEXT.md`, `odoo_migrator_architecture_assessment.md`, `odoo_migrator_verification_addendum.md`, and live repository verification (`PREFLIGHT-00`, 14 November 2026).  
**Audience:** Implementation AI agents with limited context, technical reviewers, and project owner.  
**Companion policy:** `PROJECT_RULES.md` is mandatory for every task.  
**Decision:** Preserve the current modular, offline migration engine; **no rewrite**, no new platform, and no wholesale rule-file splitting.

> **Evidence qualification:** `PREFLIGHT-00` verified the live repository at commit `d3fcc0eaa62bf6fc127cd7bf6e495e40e0b5e605` and resolved the structural discrepancies between the earlier audit reports (`src/odoo_migrator/rules/evaluation.py` + `src/odoo_migrator/rules/engine.py`, `src/odoo_migrator/config.py`, `src/odoo_migrator/cli.py`, and rule IDs). Agents must still inspect the target files before each task and never change a similarly named symbol on a guess.

## 0. Implementation contract for every agent

1. Read **both** this file and `PROJECT_RULES.md` in full, then inspect the relevant source and tests before editing.
2. Implement **one TASK ID at a time**. Each task is a bounded change, not permission for unrelated cleanup.
3. Before the task: provide a 3–8 sentence summary of the **verified root cause, exact files, intended change, and tests**. If source evidence contradicts this plan, **STOP and report** rather than silently adapting architecture.
4. Add a regression test reproducing the reported bug **before** its fix whenever feasible; confirm it fails for the expected reason.
5. Preserve CLI/Web behavior parity, backward-compatible report formats, current offline execution, scan determinism, conservative fix policy, and existing golden tests unless an approved, explicit contract change requires otherwise.
6. Run focused tests first, then all applicable quality gates. Report commands, actual outputs, skipped checks, and unexpected changes. Never claim a test was run if it wasn't. Distinguish pre-existing baseline failures from new regressions.
7. Never regenerate golden reports automatically, waive assertions, delete tests, reclassify `MANUAL` findings as `SAFE_AUTO`, or bypass Git/source guards merely to achieve passing tests.
8. Each task ends with **human-review checkpoint**: list changed paths, before/after behavior, acceptance criteria status, outstanding risks, and a minimal revert strategy. No automatic continuation through a failed checkpoint.
9. **Git and worktree safety:** The baseline working tree contains pre-existing staged/deleted frontend assets (`AD src/odoo_migrator/web/static/assets/index-BZ7HyOOi.css`, `AD src/odoo_migrator/web/static/assets/index-DS04204i.js`) and untracked project documentation (`ARCHITECTURE_REFACTOR_PLAN.md`, `GEMINI.md`, `MIGRATOR_GENERIC_MIGRATION_CHECKLIST.md`, `PROJECT_CONTEXT.md`, `PROJECT_RULES.md`, `docs/`). Execute implementation in an appropriately isolated branch or clean worktree without destroying, overwriting, or accidentally committing existing user changes. Do not run destructive Git cleanup commands (`git reset --hard`, `git checkout --`, `git clean`).
10. **No licensing, credit, cloud, desktop packaging, or AI implementation in this plan.** Only preserve architectural seams for those future features.

### Priority definitions

- **Safety/Correctness (blocker):** Current behavior could introduce unsafe code changes, destroy backups, or present incomplete scans as success.
- **Current-functionality bug:** Existing advertised settings, commands, or safety boundaries do not behave correctly.
- **Architecture/Governance:** Maintainability, independence, CI enforcement, and durable incident knowledge.
- **Deferred:** Performance optimizations or future features without proven need.

### Dependency map & revised implementation order

```text
PREFLIGHT-00 (completed at d3fcc0eaa62bf6fc127cd7bf6e495e40e0b5e605)
    |
    v
PLAN-ALIGN-00 (completed — plan aligned with live checkout)
    |
    +--> SAFE-01 (unsafe dependency auto-fix; alters rule_set_fingerprint)
    +--> SAFE-02 (fix-policy & fix-risk gate in FixEngine)
    +--> SAFE-03 (backup collision / Web dirty-tree default / partial writes)
    +--> CORE-01 (evaluator crash in PY19-CREATE-MODEL-MULTI-001 + fail-closed scan)
    |
    +--> BASE-01 (stabilize pre-existing doctor/offline baseline failures & approved post-SAFE-01 golden sync)
    |
    +--> CORE-02 (scope configuration and reports)
    +--> CORE-03 (protected reference paths)
    +--> CORE-04 (cli.py `odoo-migrator index` cache-path & version validation)
    |
    +--> ARCH-01 (domain boundary) --> ARCH-02 (rule/fixer knowledge boundary)
    +--> GOV-01 (incident corpus) --> QA-01 (contract checks) --> QA-02 (CI)
    +--> UX-01 (optional current UI defects in RunView.tsx)
    +--> PERF-01 (idle poll in App.tsx only, optional)
    |
    +--> DOC-01 (docs and project-rule linkage)
    +--> RELEASE-GATE (evidence-based readiness, not a declaration of readiness)
```

**Execution order:**
1. `SAFE-01` → 2. `SAFE-02` → 3. `SAFE-03` → 4. `CORE-01` → 5. `BASE-01` → 6. `CORE-02` → 7. `CORE-03` → 8. `CORE-04` → 9. `ARCH-01` → 10. `ARCH-02` → 11. `GOV-01` → 12. `QA-01` → 13. `QA-02` → 14. `UX-01` (optional) → 15. `PERF-01` (optional) → 16. `DOC-01` → 17. `RELEASE-GATE`.

The safety and correctness blocker tasks (`SAFE-01`, `SAFE-02`, `SAFE-03`, `CORE-01`) execute first at the highest priority, followed immediately by `BASE-01` to establish a 100% green, reproducible regression baseline once `SAFE-01`'s rule policy change is finalized. Establish essential QA checks **concurrently with** their relevant fixes; do not wait until the end to add protection.

## 1. PREFLIGHT-00 — Identify the real repository and establish a baseline (COMPLETED)

**Priority:** Mandatory gate. **Status:** COMPLETED (PASS). **Scope:** inspection only. **Effort:** Small.  
**Purpose:** Prevent implementation against a different checkout/API than the audit.

**Instructions**

1. Record `git rev-parse HEAD`, `git branch --show-current`, `git status --short`, Python version, Node version (if applicable), and the existing test/build commands as declared in `pyproject.toml` and `frontend/package.json`. Do not alter existing staged or untracked files.
2. Verify the existence and real definitions of: `RuleEvaluationResult`, `_eval_py_create_model_multi`, `FixEngine.propose`, `FixEngine.apply`, `SAFE_FIX_ALLOWLIST`, `run_migration_scan`, `ScannerOrchestrator`, `ScopePolicy`, CLI index commands, protected-tree helpers, and incident schema/test corpus.
3. Resolve discrepancies between the original audit, the addendum, and `PROJECT_CONTEXT.md` **using checked-out code**. In particular check the exact `RuleEvaluationResult` definition and rule ID (`PY17-ORM-CREATE-MULTI-001` versus `PY19-CREATE-MODEL-MULTI-001`). Record a short path/symbol mapping in the task report.
4. Capture baseline results using existing tests in an isolated environment where possible. If a test depends on locally installed proprietary Odoo sources, report the dependency; do not download or fabricate them.
5. Preserve the baseline list of promoted rules, allowlisted fixers, sample golden report digests, and current behavior of CLI and Web; no silent changes to the rule set.

**Verified Baseline Summary (`PREFLIGHT-00`)**

- **Git state:** Commit `d3fcc0eaa62bf6fc127cd7bf6e495e40e0b5e605` on branch `main`. Pre-existing worktree entries:
  - `AD src/odoo_migrator/web/static/assets/index-BZ7HyOOi.css`
  - `AD src/odoo_migrator/web/static/assets/index-DS04204i.js`
  - Untracked (`??`): `ARCHITECTURE_REFACTOR_PLAN.md`, `GEMINI.md`, `MIGRATOR_GENERIC_MIGRATION_CHECKLIST.md`, `PROJECT_CONTEXT.md`, `PROJECT_RULES.md`, `docs/`
- **Toolchain:** `.venv/bin/python` is Python `3.12.3` (system `python3` is `3.14.4`); Node is `v20.20.2`.
- **Rule & fixer baseline:** 75 active `PROMOTED` rules in `STARTER_RULES` (`src/odoo_migrator/rules/starter_rules.py`); 54 allowlisted rule IDs in `SAFE_FIX_ALLOWLIST` (`src/odoo_migrator/fixers/registry.py`); current 16→19 `rule_set_fingerprint` is `cec8bd402cc015a3740aff87190b2cc7555ee57b22554c062c688ccfef224ef5`.
- **Golden report SHA-256 digests:**
  - `tests/golden/clean_odoo19_report.json`: `3e8a3c17b8e85216b42f24819069c1a029c049d2ed878409b6a3f63e273eb547`
  - `tests/golden/migrated_live_report.json`: `7f13d42bb46cab59ce2983a3e66ba69d228ba75aec9093632a66919f60e6e8d9`
- **Pre-existing baseline test results:**
  - `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -p no:cacheprovider -q -m "not odoo_source" tests/unit tests/integration tests/web_api`: **355 passed, 6 failed, 1 deselected**.
  - The **6 pre-existing failing tests** and their verified causes are:
    1. `tests/unit/test_benchmarks.py::test_clean_odoo19_benchmark` — `rule_set_fingerprint` mismatch: current 75-rule registry produces `cec8bd402cc015a3740aff87190b2cc7555ee57b22554c062c688ccfef224ef5`, whereas `tests/golden/clean_odoo19_report.json` holds `d7acd26791cea0df1f41777f40360cb12be2234c113701638bb97357174aead5`.
    2. `tests/unit/test_benchmarks.py::test_migrated_live_benchmark` — same `rule_set_fingerprint` mismatch against `tests/golden/migrated_live_report.json`.
    3. `tests/unit/test_doctor.py::test_doctor_offline_guarantee` — `check_offline_guarantee()` in `src/odoo_migrator/doctor.py:297` inspects process-wide `sys.modules` for `("requests", "httpx", "urllib.request", "openai")`. When pytest plugins or `fastapi.testclient` (used by `tests/web_api/test_api.py`) load `urllib.request` or `httpx` in the same test runner process, the check fails even though `odoo_migrator` never imports them.
    4. `tests/unit/test_doctor.py::test_run_doctor_healthy` — fails in the combined test run due to the same `sys.modules` pollution in `check_offline_guarantee()`.
    5. `tests/integration/test_offline.py::test_core_runtime_never_imports_network_libraries` — fails in the combined test run because it also asserts `mod not in sys.modules` across the shared pytest process after `httpx` / `urllib.request` are imported by test infrastructure.
    6. `tests/integration/test_offline.py::test_offline_doctor_scan_and_report` — fails both in the combined run (`check_offline_guarantee`) and in isolation because `main(["doctor", "-c", str(config_file)])` returns exit code `3` instead of `0`: `check_target_index_cache()` (`src/odoo_migrator/doctor.py:163-175`) unconditionally fails when `.odoo-migrator/cache/target-v19-index.json` is absent inside `tmp_path`, even when `cfg.target.community_path` is unconfigured (`""`).

**Acceptance:** The checkout, symbols, and execution paths are unambiguously identified; discrepancies explicitly resolved; baseline limitations reported.

## 2. SAFE-01 — Remove unsafe automatic dependency injection (ISS-03)

**Priority:** Safety blocker. **Dependencies:** PREFLIGHT-00, PLAN-ALIGN-00. **Effort:** Small.  
**Verified paths:** `src/odoo_migrator/rules/starter_rules.py` (`MAN19_DEP_COMODEL_MISSING` at lines 3364–3389, `_eval_manifest_comodel_depend` at lines 1591–1659), `src/odoo_migrator/fixers/registry.py` (`SAFE_FIX_ALLOWLIST` at line 56), `src/odoo_migrator/fixers/engine.py` (`get_default_fixer_registry` at line 120, `_verify_rescan_cleared` at lines 471–479), `src/odoo_migrator/fixers/rewriters/manifest_version.py` (active rewriter `generate_manifest_comodel_dependency_patch` at lines 186–270; unreferenced dead function `generate_manifest_add_comodel_depend_patch` at lines 448–552); existing comodel fixture `tests/fixtures/positive/manifest_comodel_dep.py` and manifest/fixer unit tests (`tests/unit/test_generic_migration_rules.py`, `tests/unit/fixers/`). *(Note: `inc_008_unknown_comodel_pos_config` does not exist in `tests/fixtures/incidents/`; `inc_008` is `tests/fixtures/incidents/inc_008_batch_create`.)*

**Verified defect:** `MAN19-DEP-COMODEL-001` is currently declared `FixPolicy.SAFE_AUTO` / `FixRisk.MECHANICAL`, included in `SAFE_FIX_ALLOWLIST`, and wired in `get_default_fixer_registry()` to `generate_manifest_comodel_dependency_patch`, which automatically injects missing provider modules (such as `point_of_sale` when encountering `pos.config`) into `__manifest__.py['depends']` despite semantic/business consequences. In addition, `src/odoo_migrator/fixers/rewriters/manifest_version.py:448-552` contains an unreferenced function `generate_manifest_add_comodel_depend_patch` that hardcodes a fallback default `"point_of_sale"` at line 501.

**Implementation steps**

1. Reproduce the **proposal** on a synthetic addon (`depends=['base']`, `Many2one('pos.config')`, or using `tests/fixtures/positive/manifest_comodel_dep.py`) without touching customer code.
2. Keep detection and the explanatory finding; change `MAN19-DEP-COMODEL-001` (`MAN19_DEP_COMODEL_MISSING` in `src/odoo_migrator/rules/starter_rules.py`) to `FixPolicy.MANUAL` and `FixRisk.SEMANTIC`, remove `"MAN19-DEP-COMODEL-001"` from `SAFE_FIX_ALLOWLIST` (`src/odoo_migrator/fixers/registry.py`) and `get_default_fixer_registry()` (`src/odoo_migrator/fixers/engine.py`), remove its special-case auto-fix rescan shortcut in `FixEngine._verify_rescan_cleared` (`src/odoo_migrator/fixers/engine.py:471-479`), and ensure no fallback auto-dependency mutation can execute for this rule.
3. Quarantine or remove the unsafe hardcoded `"point_of_sale"` default in the unreferenced `generate_manifest_add_comodel_depend_patch` function (`src/odoo_migrator/fixers/rewriters/manifest_version.py:448-552`) and ensure neither `generate_manifest_comodel_dependency_patch` nor `generate_manifest_add_comodel_depend_patch` is reachable as an automatic fixer.
4. Update existing tests that previously expected `SAFE_AUTO` or automatic dependency injection for `MAN19-DEP-COMODEL-001` (and the allowlist count in `tests/unit/fixers/`) to assert `MANUAL` / `SEMANTIC` and `SKIPPED_UNSAFE` / `SKIPPED_NOT_ALLOWLISTED`, with a documented policy reason. Do not simply delete tests.
5. Add a negative patch assertion for the comodel dependency scenario: no *unapproved* proposed edit may modify `depends`; explicitly allow only unrelated safe edits (such as `MAN19-VERSION-PREFIX-001`) when separately eligible.
6. **Rule-set fingerprint impact:** Because `compute_rule_set_fingerprint` includes `fix_policy` and `fix_risk` for every active rule, changing `MAN19-DEP-COMODEL-001` from `SAFE_AUTO`/`MECHANICAL` to `MANUAL`/`SEMANTIC` will deterministically change `rule_set_fingerprint` from `cec8bd402cc015a3740aff87190b2cc7555ee57b22554c062c688ccfef224ef5` to a new value. Record the old and new `rule_set_fingerprint` in the task report; do **not** regenerate `tests/golden/*.json` inside `SAFE-01` (golden alignment is handled explicitly in `BASE-01` after `SAFE-01` is reviewed).

**Acceptance criteria**

- The comodel dependency check (`tests/fixtures/positive/manifest_comodel_dep.py` and synthetic repro) still produces a useful **manual** finding.
- Neither CLI nor Web nor a direct `FixEngine` call can auto-add `point_of_sale` (or any other provider module) for `MAN19-DEP-COMODEL-001`.
- Existing unrelated mechanical manifest-version fixes (`MAN19-VERSION-PREFIX-001`) and merged-module remaps (`MAN19-DEP-MISSING-001`) remain functional, if separately eligible.
- Positive/negative/ambiguous fixture and full fixer regression checks pass; the expected `rule_set_fingerprint` change is documented.

**STOP if:** the same unsafe auto-dependency mutation is reachable under a different rule ID; report the cross-rule impact before changing it. **Revert:** restore only the task's rule registration/policy change if regression occurs; never re-enable it merely to satisfy legacy test expectations.

## 3. SAFE-02 — Enforce finding-level fix eligibility consistently (ISS-09, part A)

**Priority:** Safety blocker. **Dependencies:** PREFLIGHT-00, SAFE-01. **Effort:** Small.  
**Verified paths:** `src/odoo_migrator/fixers/engine.py` (`FixEngine.propose` at lines 212–227), `src/odoo_migrator/fixers/registry.py` (`FixerRegistry.check_eligibility` at lines 94–139), `src/odoo_migrator/operations.py`, eligibility unit tests in `tests/unit/fixers/`.

**Verified defect:** In `src/odoo_migrator/fixers/engine.py:213-220`, a six-rule exception (`MAN19-DEP-MISSING-001`, `XML19-VIEW-INHERIT-MISSING-001`, `XML19-VIEW-XPATH-BROKEN-001`, `PY19-MODEL-INHERIT-MISSING-001`, `XML17-VIEW-ATTRS-001`, `XML17-VIEW-STATES-001`) permits rewriters to run even when an individual `Finding` has `finding.fix_policy != FixPolicy.SAFE_AUTO`, and `FixEngine.propose` does not verify `finding.fix_risk is FixRisk.MECHANICAL` on the finding instance.

**Implementation steps**

1. Create a test passing a `MANUAL`/`SEMANTIC` finding for one of the six rules directly to `FixEngine.propose` and `FixEngine.run`.
2. Remove the six-rule bypass and enforce the four-gate invariant (`SAFE-002` in `PROJECT_RULES.md`): **for an automatic patch to be proposed, the evaluated `Finding` (`finding.fix_policy is FixPolicy.SAFE_AUTO` and `finding.fix_risk is FixRisk.MECHANICAL`) AND the `RuleDefinition` (`PROMOTED`, `SAFE_AUTO`, `MECHANICAL`) AND `SAFE_FIX_ALLOWLIST` AND a registered rewriter must all permit a mechanical auto fix**.
3. Audit all direct and CLI/Web entry paths (`FixEngine.propose`, `FixEngine.apply`, `FixEngine.run`, `operations.py`) for consistent eligibility. Do not conflate *declared rule default policy* with *per-finding policy overrides* (and ensure any test helpers that construct synthetic `Finding` objects for those six rules set `fix_policy=FixPolicy.SAFE_AUTO` and `fix_risk=FixRisk.MECHANICAL` when testing legitimate mechanical fixes).
4. Do not replace explicit postconditions with generic no-op checks without a separate semantic equivalence review; retain meaningful rule-specific validation.

**Acceptance:** All manual/semantic/contextual findings are rejected *before rewriter invocation* with `FixStatus.SKIPPED_UNSAFE`; dynamic downgrades remain effective; legitimate mechanical findings still propose the same byte-preserving patches; accounting remains consistent. **STOP if:** removing the bypass silently suppresses documented legitimate fixes from real rule evaluations—investigate the evaluator contract first, never bypass policy.

## 4. SAFE-03 — Backups, dirty trees, and multi-file partial failure (ISS-09, parts B–D)

**Priority:** Safety blocker for backup/dirty-tree; reliability review for batch writes. **Dependencies:** PREFLIGHT-00, SAFE-02. **Effort:** Medium.  
**Verified paths:** `src/odoo_migrator/fixers/engine.py` (`FixEngine.apply` at lines 374–388), `src/odoo_migrator/operations.py` (`fix_operation` at lines 139–198), `frontend/src/Operations.tsx` (line 99: `allow_dirty: !Boolean(options.protect_dirty)`), direct/API safety tests.

**Implementation steps**

1. Reproduce the `.orig` backup-overwrite case in `FixEngine.apply` (`src/odoo_migrator/fixers/engine.py:378`, where `b_dir / f"{path.name}.orig"` overwrites previous backups when two sequential fixes run on the same file or same basename). Fix backup creation so a previous original cannot be overwritten, using a collision-proof, exclusive creation (`"xb"`) immutable backup identity consistent with `operations.py:164` (`uuid.uuid4().hex + "-" + Path(path).name + ".orig"` or preserving the initial pre-run snapshot without overwriting). Verify which original or intermediate state each backup represents.
2. Default the Web UI (`frontend/src/Operations.tsx`) to **protect dirty Git working trees**, matching the safer CLI default (`allow_dirty: false` unless the user explicitly enables an `--allow-dirty` override). Do not rebuild or overwrite tracked `src/odoo_migrator/web/static/assets/` during this task unless running in an isolated build verification step that preserves the working tree. If a user explicitly opts out of dirty-tree protection, expose an explicit warning and make backup/recovery expectations clear; no silent opt-out.
3. Verify Git cleanliness and backup checks at the actual mutation boundary (not only at preview), including stale source detection.
4. Create a synthetic multi-file failure test: file 1 succeeds, file 2 fails. Assert accurate partial-failure status, exact list of modified files, and no claim of all-or-nothing atomicity. Add safe recovery instructions or a bounded preflight check where justified. **Do not claim project-level transactions.**
5. Prefer small changes that make failure outcomes explicit and recoverable; design a transactional rollback mechanism only if a separate evidence-based requirement justifies it.

**Acceptance:** Original backups are never silently overwritten; dirty Git protection is enabled by default in Web; opt-out is explicit; partial batch failures report exactly what changed; atomic per-file writes and source digests remain intact. **STOP if:** proposed backup/rollback code weakens path guards, overwrites unrelated files, or pretends to provide transactional semantics it cannot guarantee.

## 5. CORE-01 — Fix evaluator crash and fail closed on incomplete scans (ISS-01)

**Priority:** Correctness blocker. **Dependencies:** PREFLIGHT-00, SAFE-02. **Effort:** Medium.  
**Verified paths:** `src/odoo_migrator/rules/starter_rules.py` (`_eval_py_create_model_multi` at lines 5117–5180, bound to `PY19_CREATE_MODEL_MULTI` / rule ID `PY19-CREATE-MODEL-MULTI-001` at lines 5439–5468), `src/odoo_migrator/rules/evaluation.py` (`RuleEvaluationResult` at lines 33–40), `src/odoo_migrator/rules/engine.py` (`RuleEngine.evaluate` at lines 45–105, `RuleEngine._create_finding` at lines 215–224), `src/odoo_migrator/analysis.py`, `src/odoo_migrator/operations.py`, CLI and Web worker error propagation, unit/integration tests.

**Verified defect:** In `src/odoo_migrator/rules/starter_rules.py:5157-5158`, `_eval_py_create_model_multi` (for rule `PY19-CREATE-MODEL-MULTI-001`) handles `create_pattern == "complex"` by calling `RuleEvaluationResult(..., fix_policy_override=FixPolicy.MANUAL, fix_risk_override=FixRisk.SEMANTIC)`. However, `RuleEvaluationResult` in `src/odoo_migrator/rules/evaluation.py:33-40` only defines `(state, reason, evidence=(), target_context={}, items=())`, while `RuleEngine._create_finding` in `src/odoo_migrator/rules/engine.py:215-224` already reads per-finding policy overrides from `result.target_context.get("fix_policy")` and `result.target_context.get("fix_risk")` (or `item.get(...)`) and strips those keys when building `Finding.target_context` (lines 164–168). Passing `fix_policy_override`/`fix_risk_override` raises `TypeError` and aborts the scan.

**Implementation steps**

1. Reproduce with a synthetic multi-branch `create(self, vals)` method (`create_pattern == "complex"`); capture the exact `TypeError` and call path in the current checkout.
2. Use the existing `target_context` policy-override mechanism in `_eval_py_create_model_multi` (`"fix_policy": FixPolicy.MANUAL, "fix_risk": FixRisk.SEMANTIC` inside `target_context` of `RuleEvaluationResult`) consumed by `RuleEngine._create_finding` (`src/odoo_migrator/rules/engine.py:215-224`). **Do not introduce redundant `fix_policy_override` / `fix_risk_override` fields on `RuleEvaluationResult`.** Classify complex/ambiguous `create()` overrides as `FixPolicy.MANUAL` / `FixRisk.SEMANTIC`.
3. Add an evaluator exception boundary: if any evaluator raises an unexpected exception during `RuleEngine.evaluate` / `run_migration_scan`, preserve a structured fatal diagnostic, mark the scan **failed/incomplete** (fail closed per `SAFE-010`), ensure fatal CLI exit code `3` and Web run failure state, and never emit a normal clean/partial report or allow `fix --safe` / `fix --propose` to proceed on an incomplete scan.
4. Verify no partial analysis artifact is accepted as a complete report by baseline creation, report comparison, fix preparation, UI, or worker. Do not catch evaluator exceptions and silently continue as if findings are exhaustive.
5. Add tests for: complex `create()` override producing a `MANUAL`/`SEMANTIC` finding for `PY19-CREATE-MODEL-MULTI-001`, simple supported `create()` override remaining `SAFE_AUTO`/`MECHANICAL`, unexpected evaluator exception failing closed (CLI exit code `3` and Web failure state), and blocked auto-fix following evaluator failure.

**Acceptance:** No `TypeError`; complex `create()` branches produce `MANUAL`/`SEMANTIC` findings under `PY19-CREATE-MODEL-MULTI-001`; unexpected evaluator failure is surfaced and blocks mutation; CLI and Web agree; no misleading `0 findings / success` result.

## 6. BASE-01 — Stabilize pre-existing baseline failures and synchronize approved golden fingerprints

**Priority:** Baseline integrity gate. **Dependencies:** SAFE-01, CORE-01. **Effort:** Small.  
**Verified paths:** `src/odoo_migrator/doctor.py` (`check_target_index_cache` at lines 163–199, `check_offline_guarantee` at lines 297–310), `tests/unit/test_doctor.py`, `tests/integration/test_offline.py`, `tests/unit/test_benchmarks.py`, `tests/golden/clean_odoo19_report.json`, `tests/golden/migrated_live_report.json`.

**Verified pre-existing failures to resolve:**
- **Doctor cache check under unconfigured target sources:** `check_target_index_cache(cfg, cli_overrides)` in `src/odoo_migrator/doctor.py:163-175` returns `passed=False` whenever `.odoo-migrator/cache/target-v19-index.json` does not exist, even when `cfg.target.community_path` is empty (`""`) and `check_target_source(cfg)` explicitly passes with `"No target community path configured"`. This causes `tests/integration/test_offline.py::test_offline_doctor_scan_and_report` (`main(["doctor", "-c", str(config_file)])` in an isolated `tmp_path`) to fail with exit code `3`.
- **Offline guarantee test isolation and module-level verification:** `check_offline_guarantee()` in `src/odoo_migrator/doctor.py:297-310` and `test_core_runtime_never_imports_network_libraries()` in `tests/integration/test_offline.py:23-27` check whether `("requests", "httpx", "urllib.request", "openai")` exist anywhere in `sys.modules`. When pytest plugins or `tests/web_api/test_api.py` (`fastapi.testclient` -> `httpx`) run in the same pytest process, `httpx` and `urllib.request` are present in `sys.modules`, causing `test_doctor_offline_guarantee`, `test_run_doctor_healthy`, `test_core_runtime_never_imports_network_libraries`, and `test_offline_doctor_scan_and_report` to fail due to test-runner process state rather than `odoo_migrator` imports.
- **Golden report `rule_set_fingerprint` mismatch:** `tests/golden/clean_odoo19_report.json` and `tests/golden/migrated_live_report.json` contain an older `rule_set_fingerprint` (`d7acd267...`) that neither matches the pre-`SAFE-01` 75-rule fingerprint (`cec8bd40...`) nor the post-`SAFE-01` fingerprint.

**Implementation steps**

1. **Doctor unconfigured target cache behavior:** In `src/odoo_migrator/doctor.py`, when `not cfg.target.community_path` and no explicit `--cache` override / existing cache file is present, `check_target_index_cache` should pass with an informational message (consistent with `check_target_source` and `check_target_version_match`) rather than failing a configuration that intentionally omits a target source tree. When `cfg.target.community_path` IS configured (or an explicit `--cache` path is supplied or a corrupt cache exists), preserve the strict failure check.
2. **Offline guarantee verification and isolation:** Update `check_offline_guarantee()` and `tests/integration/test_offline.py` so that:
   - Core offline verification inspects `odoo_migrator` modules/AST imports (or verifies in a clean subprocess / isolated import check that importing and running `odoo_migrator` never loads `requests`, `httpx`, `urllib.request`, or `openai`), and only flags `sys.modules` entries if they were imported by `odoo_migrator` rather than by `pytest`/`starlette.testclient`.
   - Running the full pytest suite in a single invocation (`tests/unit tests/integration tests/web_api`) produces deterministic, order-independent pass results for `test_doctor.py` and `test_offline.py`.
3. **Golden report fingerprint review & update (requires explicit approval):**
   - Preserve the original `tests/golden/clean_odoo19_report.json` and `tests/golden/migrated_live_report.json` until `SAFE-01` is finalized.
   - Verify that every field in the generated benchmark reports (`summary`, `findings`, `diagnostics`, `config_fingerprint`, `target_index_fingerprint`, `schema_version`) matches the golden files **except** `rule_set_fingerprint`.
   - With explicit owner approval for the post-`SAFE-01` `rule_set_fingerprint`, update only `rule_set_fingerprint` in `tests/golden/clean_odoo19_report.json` and `tests/golden/migrated_live_report.json` and record the exact before/after SHA-256 digests. Never regenerate golden files blindly.

**Acceptance:** All 6 pre-existing failures are resolved cleanly; running `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -p no:cacheprovider -q -m "not odoo_source" tests/unit tests/integration tests/web_api` passes 100% regardless of test collection order; pre-existing failures and new regressions are unambiguously separated.

## 7. CORE-02 — Make ScanConfig and scope semantics truthful (ISS-02)

**Priority:** Current-functionality bug. **Dependencies:** PREFLIGHT-00, CORE-01, BASE-01. **Effort:** Medium.  
**Verified paths:** `src/odoo_migrator/config.py` (`ScanConfig`), `src/odoo_migrator/analysis.py`, `src/odoo_migrator/scanners/orchestrator.py`, `src/odoo_migrator/rules/scope.py`, `src/odoo_migrator/domain/report.py`, tests/golden fixtures, Web settings (`frontend/src/Settings.tsx`).

**Reported defect:** `include_tests`, `include_demo`, `include_vendor`, `include_description_assets` are accepted and fingerprinted in `ScanConfig` (`src/odoo_migrator/config.py`) but not enforced in `ScannerOrchestrator` or `run_migration_scan`. `TEST`/`DEMO` observations are filtered out by rules that only declare `scopes=(Scope.RUNTIME,)` even when `include_tests=True` / `include_demo=True`.

**Implementation steps**

1. Define and document **separately** what each flag means for file scanning, finding evaluation, reports, and auto-fix eligibility. Preserve conservative safety defaults. Treat `include_tests=True` as permission to *analyze*, not automatic permission to modify test files.
2. Add test matrix for each scope enabled/disabled; use a fixture with deliberately detectable issues in `TEST`, `DEMO`, `VENDOR`, `DESCRIPTION`, and `RUNTIME` locations.
3. Wire configuration into the scanner/orchestrator or canonical inclusion policy; excluded files must not generate findings from disabled scopes. Keep cross-addon context semantics correct when excluded files are removed.
4. Evaluate `TEST`/`DEMO` observations through an explicit, safe applicability rule when enabled; retain impact/confidence calibration and never accidentally promote a test/demo finding to a confirmed runtime blocker or unsupported auto-fix.
5. Populate `ignored_scopes` (in `MigrationReport`) consistently, update report/golden expectations with explicit approval if `ignored_scopes` changes default report output, and test baseline compatibility/fingerprint behavior.

**Acceptance:** Each flag produces the specified observable behavior; no surprise `VENDOR`/`DESCRIPTION` findings when off; tests/demo no longer silently disappear when the feature claims to include them; runtime scanning and existing safe-fix behavior do not regress. **STOP if:** scope semantics would expand mutation to non-runtime files without a separate reviewed policy.

## 8. CORE-03 — Protect actual reference trees without blocking customer projects (ISS-05)

**Priority:** Current-functionality/safety boundary. **Dependencies:** PREFLIGHT-00. **Effort:** Small–Medium.  
**Verified paths:** `src/odoo_migrator/fixers/git.py` (`READONLY_REFERENCE_PATHS`, `_is_readonly_reference_tree`), `src/odoo_migrator/reporting/json_report.py` (`register_protected_tree`, `is_protected_reference_tree`, `assert_safe_write_target`), path-validation call sites in `src/odoo_migrator/operations.py`, source-protection tests.

**Implementation steps**

1. Reproduce false positives with directories containing `client_odoo19_migration` (blocked by substring match in `fixers/git.py:18`) and `/odoo19/` (blocked by path-part match in `reporting/json_report.py:34`) **outside** any configured upstream target root.
2. Define one canonical resolved-path containment helper using explicitly configured Community/Enterprise/additional reference roots and any verified product-managed reference trees (`_PROTECTED_TREES`, `ODOO_PROTECTED_TREES`, and configured `target.community_path` / `target.enterprise_path`); use the same helper at all mutation/output boundaries.
3. Verify resolved symlinks and sibling paths; user workspaces outside reference trees must be allowed; actual target tree descendants must remain read-only. Recheck at write time as appropriate.
4. Cover path traversal and symlink cases using temporary fixtures. Preserve existing rejection of genuinely protected upstream paths.

**Acceptance:** Name coincidence does not block customer workspaces; no report/fix writes to configured reference roots; protection is consistent across CLI, Web, and direct calls. **STOP if:** the canonical helper cannot obtain trusted configured roots; do not fall back to arbitrary substring denial or unguarded writing.

## 9. CORE-04 — Repair cache-path mismatch; restrict versions to validated paths (ISS-04)

**Priority:** Current bug now; future expansion later. **Dependencies:** PREFLIGHT-00. **Effort:** Small–Medium.  
**Verified paths:** `src/odoo_migrator/cli.py` (`index_parser` at lines 64–94), `src/odoo_migrator/operations.py` (`default_index_cache_path` at lines 34–38, `execute` `"index"` branch at lines 228–250), `src/odoo_migrator/analysis.py` (`resolve_configured_target_index` at lines 128–156), `src/odoo_migrator/config.py`, `src/odoo_migrator/rules/packs.py`, `src/odoo_migrator/fixers/rewriters/manifest_version.py`, `src/odoo_migrator/target_index/`, CLI integration tests.

**Verified defect:** In `src/odoo_migrator/cli.py:84-89`, the `odoo-migrator index` subcommand defines `--cache` with `default=".odoo-migrator/cache/target-v19-index.json"` instead of `default=None` (whereas `doctor`, `scan`, `fix`, and `validate` use `default=None`). Consequently, `options.get("cache_path")` is always truthy when running `odoo-migrator index -c /path/to/odoo-migrator.toml`, bypassing `default_index_cache_path(cfg, options)` (`src/odoo_migrator/operations.py:34-38`) and writing the cache relative to `Path.cwd()` instead of beside the config file where `scan`, `doctor`, `fix`, and `validate` look for it.

**Implementation steps**

1. Change `index_parser` in `src/odoo_migrator/cli.py:84-89` so `--cache` defaults to `None`, ensuring `odoo-migrator index` and `odoo-migrator scan` (as well as `doctor`, `fix`, and `validate`) use `default_index_cache_path(cfg, options)` consistently under identical configuration, including non-default `-c /path/to/config.toml` locations. Also ensure `resolve_configured_target_index` in `src/odoo_migrator/analysis.py` resolves relative cache paths consistently. Test warm-cache reuse; never require rebuilding solely due to divergent defaults.
2. Parameterize hardcoded target-version comparisons only where supported by actual config types. Assert supported version pairs using an explicit known/validated capability registry (`(16, 19)`, `(17, 19)`, `(18, 19)`), not arbitrary arithmetic pack name generation.
3. Unsupported `(source_version, target_version)` must fail early and clearly (`Config.validate()` / `compose_packs()`); never produce a misleading clean scan. Existing documented 16/17/18 → 19 paths must remain supported.
4. Review version-specific findings, cache metadata, and baseline/report fingerprints for correctness. Avoid broad multi-version API changes or silently enabling 16→18 / 17→20 / 19→21 without real rules and regression corpora.

**Acceptance:** `odoo-migrator index` and `odoo-migrator scan` share the exact same cache path; current target-19 behavior unchanged except bugs; unsupported version pairs fail explicitly; no false claim that multi-version migration is now implemented.

## 10. ARCH-01 — Remove upward `domain → fixers` dependency (ISS-08, part A)

**Priority:** Targeted architectural correction. **Dependencies:** safety tasks and BASE-01. **Effort:** Small.  
**Verified paths:** `src/odoo_migrator/domain/report.py` (imports `SAFE_FIX_ALLOWLIST` from `odoo_migrator.fixers.registry` at lines 46 and 75), canonical report construction in `src/odoo_migrator/analysis.py` / `src/odoo_migrator/operations.py`, summary tests.

**Implementation steps**

1. Verify all call sites computing `safe_auto_fixable`/`safe_fixes_available` (`classify_finding_group` and `has_safe_automatic_fix` in `src/odoo_migrator/domain/report.py`).
2. Eliminate `domain` import of `SAFE_FIX_ALLOWLIST` from `odoo_migrator.fixers.registry` by injecting the allowlisted rule IDs (or moving the pure allowlist constant to a neutral/domain-accessible boundary or passing it from the application layer). **Do not equate a `SAFE_AUTO` label with actual executable eligibility without allowlist and registered rewriter checks.**
3. Preserve report field names, counts, fingerprints, JSON serialization, and caller compatibility where feasible.
4. Add an automated architecture import-boundary check (at minimum `domain` may not import `fixers` or `rules`).

**Acceptance:** No `domain → fixers/rules` imports; all safe-fix summary counts remain correct for allowed, disallowed, and dynamically downgraded findings.

## 11. ARCH-02 — Decouple rule evaluation from fixer-specific knowledge (ISS-08, part B)

**Priority:** Targeted architectural correction. **Dependencies:** ARCH-01. **Effort:** Medium.  
**Verified paths:** `src/odoo_migrator/rules/starter_rules.py` (8 import sites from `odoo_migrator.fixers.rewriters.*` at lines 1698, 1730, 1910, 1962, 2042, 2189, 2392, 2539), `src/odoo_migrator/fixers/rewriters/*.py` (imports of `remap_field_path` at `py_simple_rewriters.py:2371` and `KNOWN_COMODEL_MODULE_MAP` at `xml_chatter_and_cron.py:1948`), a minimal **neutral** shared knowledge module, relevant rule/fix tests.

**Implementation steps**

1. Enumerate import sites, ownership, and behavior of each shared version-specific map/helper (`KNOWN_ODOO19_MODEL_RENAMES`, `_KNOWN_XML_REF_REMAPS`, `_KNOWN_MODULE_REMAPS`, `_KNOWN_VIEW_INHERIT_REMAPS`, `_candidate_xpath_replacements`, `KNOWN_COMODEL_MODULE_MAP`, `remap_field_path`, and shared `xml_attrs_states` domain/expression helpers).
2. Move **only genuinely shared pure data and pure functions** to a neutral dependency module, e.g. `src/odoo_migrator/migration_knowledge/remaps_v19.py`, that imports neither `rules` nor `fixers`. Keep evaluator-only and rewriter-only logic in their respective packages.
3. **Do not put the shared module under `rules/`** if `fixers` imports it and package-level cycle remains; the verification addendum suggested `rules/remaps_v19.py`, which is not the clearest boundary. If import resolution dictates another neutral path, document why.
4. Replace imports incrementally with exact behavior-preserving tests and a static import graph check. No change to rule IDs, confidence, source edits, remap values, or output formatting.
5. Do not split `starter_rules.py` or `py_simple_rewriters.py` by file size alone.

**Acceptance:** Rules do not import private fixer helpers; versioned knowledge is owned neutrally; no new `fixers ↔ rules` cycles due to shared knowledge; golden output and patch bytes remain equivalent.

## 12. GOV-01 — Make the incident corpus the persistent development record

**Priority:** High governance value. **Dependencies:** PREFLIGHT-00, SAFE-01. **Effort:** Medium.  
**Verified paths:** `tests/fixtures/incidents/`, `tests/fixtures/incidents/schema.py`, `tests/unit/test_regression_corpus.py`, onboarding docs; **not** the dormant `src/odoo_migrator/incidents/` runtime package unless proven needed.

**Verified finding:** `src/odoo_migrator/incidents/` (`IncidentRecord`, `IncidentLifecycle`) has no runtime consumers outside `tests/unit/rules/test_incidents.py`; the active regression corpus in `tests/fixtures/incidents/` (`schema.py`: `IncidentMetadata`, `IncidentProvenance`, `CorpusCapability`) has 8 durable incidents (`inc_001` through `inc_008`) and 75 promoted rules.

**Implementation steps**

1. Confirm `tests/fixtures/incidents/` (`metadata.toml`, `error.txt`, `before/`, `after/` validated by `tests/fixtures/incidents/schema.py`) as **canonical for current development**. Avoid a second parallel schema.
2. Add a concise template/checklist **within the existing corpus/documentation** requiring: incident ID, source/target versions, installation/runtime symptom, sanitized traceback, minimal synthetic repro, root cause, reason for previous miss, scope/confidence/evidence, linked Rule ID(s), fix policy and rationale, positive/negative/ambiguous tests, and resolution status.
3. First strengthen existing incident assertions in `tests/unit/test_regression_corpus.py`: for a manual incident (`expected_safe_fix = false`) assert **no unexpected auto patches on the protected semantic issue**. If auxiliary safe edits (e.g., `MAN19-VERSION-PREFIX-001`) are allowed, list them explicitly per fixture rather than blanket excluding a rule by name. Add a durable manual incident fixture for `MAN19-DEP-COMODEL-001` (`inc_009_unknown_comodel_pos_config`) if appropriate under this step.
4. Add regression linkage: each newly promoted rule must cite a durable fixture/test, or explain and document equivalent authoritative tests. Do not backfill 67 incidents with invented histories.
5. Add genericness checks to guard against project-specific assumptions without relying solely on a hardcoded blacklist of customer names. Protect secrets/private code: redact customer identifiers and never copy proprietary projects verbatim into committed fixtures without authorization.
6. Defer removing the unused `src/odoo_migrator/incidents/` runtime package until its public/API compatibility and history are checked.

**Acceptance:** An agent cannot introduce a new rule from an incident without a durable source, root cause, regression evidence, and explicit policy review. Manual incidents fail tests when an unexpected semantic auto patch appears.

## 13. QA-01 — Add high-value executable contract tests

**Priority:** Mandatory before broad feature expansion. **Dependencies:** SAFE-01/02/03, CORE-01, BASE-01, GOV-01. **Effort:** Medium.

Implement the smallest maintainable test set with these **behavioral** guarantees:

- **Fix eligibility:** `SAFE_AUTO` is only executable when *the specific finding* is mechanical, eligible, allowed, and has a registered rewriter. Handle conditional evaluator overrides; do not use a false global bijection between static rule defaults and per-finding outcomes.
- **Evaluator construction:** scan rule-evaluator call sites for invalid keyword arguments where statically knowable; add runtime branch coverage for unusual/complex bodies.
- **Fail closed:** evaluator exceptions produce failed/incomplete scans and prevent all mutation; same semantics in CLI/Web/direct entry points.
- **Offline core and layering:** architecture import restrictions with controlled allowlists for standard-library/local operations; no runtime network, AI, commercial license, or cloud dependency in the core.
- **Mutation safety:** protected targets, stale digests, overlap, syntax postconditions, rescan, idempotence, backup preservation, dirty-tree default, and partial batch failure.
- **Deterministic reports:** stable rule/finding identifiers, JSON, baseline compatibility and golden reports; fingerprint changes require explicit compatibility review.
- **Incidents:** positive, negative, ambiguous, and no unexpected auto patches in manual cases.
- **Config/version:** all scope flags and unsupported-path behavior tested end-to-end.

**Acceptance:** Each check fails on the corresponding regression (demonstrate with a controlled temporary mutation or targeted fixture, not by editing tracked production code). A green suite has documented boundaries and does **not** imply Odoo runtime/semantic correctness.

## 14. QA-02 — Minimal CI with Quality Gates (merged specification)

**Priority:** Mandatory before substantial further expansion. **Dependencies:** QA-01 and developer-path test review. **Effort:** Medium.  
**Scope:** Repository CI, not external cloud dependencies for the running migrator.

**CI architecture**

| Gate | On PR/push | Required outcome | Notes |
|---|---|---|---|
| Repo hygiene & architecture | Yes | PASS | Import boundaries, no accidental tracked build changes, no customer-specific hardcoding |
| Python unit/contract/incident tests | Yes | PASS | Resolve commands/dependencies from `pyproject.toml`; test supported Python versions |
| Python safe integration/security/golden | Yes | PASS or explicitly classified unsupported fixture | Use synthetic local sources and deterministic artifacts; no network required **at runtime** |
| Frontend type/lint/unit | Yes, if scripts exist | PASS | Resolve exact scripts from `frontend/package.json`; don't invent commands |
| Frontend build/smoke | Yes | PASS | Build to temp/artifact or isolated checkout to avoid overwriting tracked `web/static/` in developer worktree |
| Full-real-target Odoo index/benchmark | Separate opt-in/nightly/local job | Reported clearly | Proprietary Enterprise sources must not be uploaded to public runners |
| Browser E2E / desktop packaging | Separate supported job / future | PASS before relevant release | Avoid blocking initial CI on tools/artifacts absent from repo |

**Execution sequence**

1. Detect the remote hosting provider. If GitHub, use a **minimal GitHub Actions** workflow; otherwise use the native CI platform. No pipeline for cloud/runtime licensing.
2. Verify portability of all tests on clean runners (`tests/integration/test_target_index_real.py` is already marked `@pytest.mark.odoo_source` and skips when `ODOO_COMMUNITY_PATH` is absent; `tests/unit/test_packaging.py` uses concatenated string patterns for leak auditing). Add a synthetic `tmp_path` target-index integration test if needed so target-index build/cache coverage runs in standard CI without proprietary sources.
3. Configure Python and Node dependencies from the existing manifests and lockfiles; pin the CI runtime to **supported** versions (e.g., Python 3.12, Node 20), not guessed versions.
4. Run focused gates in parallel where independent, then whole integration/golden checks; cache package installs only, not user projects or private Odoo sources.
5. Ensure tests/build do not overwrite tracked frontend static assets or modify committed fixtures; report build artifact policy (committed release assets vs generated package assets) explicitly.
6. Require green checks for merge on protected branches where the repository platform supports it. Document how to run equivalent commands locally.
7. Record failing baseline tests separately; never set an existing unsafe test to unconditional `skip`/`xfail` to make CI green.

**Acceptance:** A PR that reintroduces any of ISS-01/03/09 or breaks an architecture boundary fails CI; a healthy change passes without private/local machine paths or silent fixture modification. CLI-only/offline core still runs without Internet even if CI itself installs dependencies online.

## 15. UX-01 — Recheck reported hidden `RunView` investigate/explain UI (verified in `PREFLIGHT-00`)

**Priority:** Optional current-functionality defect. **Dependencies:** PREFLIGHT-00. **Effort:** Small.

`PREFLIGHT-00` verified that `frontend/src/RunView.tsx` has two hardcoded `<div style={{ display: "none" }}>` wrappers at line 108 (Run Metadata Strip) and line 219 (`wb-investigate-accordion`, which contains Exact CLI Invocation, Process Event Timeline, Engine Diagnostics, and `result?.rule` Rule Definition Specification). When authorized, make the smallest accessible UI fix to expose the investigate/explain section cleanly without redesigning the UI/UX, and add a component test in Vitest without overwriting pre-existing staged/deleted `src/odoo_migrator/web/static/assets/` in the working tree.

## 16. PERF-01 — Optional idle polling adjustment, no SQLite rewrite (ISS-07)

**Priority:** Low. **Dependencies:** PREFLIGHT-00. **Effort:** Small.

`PREFLIGHT-00` verified unconditional 1-second polling in `frontend/src/App.tsx:172` (`setInterval(() => void refresh().catch(error), 1000)`), while run metadata listing is fast and large report blobs are stored separately in `artifacts/<uuid32>.json`, **not in SQLite rows**. When authorized, pause or slow polling during idle and resume promptly on active runs, with UI tests for status freshness. **Do not redesign SQLite or batch FixEngine rescans now.** Benchmark changes only if current workloads expose material delays.

## 17. DOC-01 — Reconcile docs and agent-independent rules

**Priority:** Medium. **Dependencies:** Functional task completion, QA-02. **Effort:** Small.

- Make `PROJECT_RULES.md` the canonical project-wide policy document.
- Keep `GEMINI.md` only as a short compatibility pointer if the existing tool needs it. Do not maintain parallel conflicting rule copies; any agent-specific pointer must direct the agent to `PROJECT_RULES.md`.
- Update documentation *only for verified actual behavior*, not stale hardcoded rule counts. Link incident workflow, CI commands, supported migration pairs, and known static-analysis limitations.
- Preserve `DECISIONS.md` architecture history; append decisions rather than rewriting past rationales.
- Ensure change log mentions altered detection/fix policy (e.g., `MAN19-DEP-COMODEL-001` manual), and any report compatibility consequences.

**Acceptance:** No contradicting project rules, no false current feature claims, and onboarding can be performed without reading old AI chat histories.

## 18. RELEASE-GATE — Evidence-based readiness review (not part of refactoring)

A commercial release must **not** be declared ready solely because the tasks above pass. Require separate evidence in these areas:

1. **Architectural/safety readiness:** all blocker tasks complete; quality gates green; known partial-write and scan-failure semantics disclosed.
2. **Detection accuracy:** a maintained corpus of real-world installation/upgrade incidents with measured known-incident detection rate, false positives, and regressions. No arbitrary accuracy promise for unseen projects.
3. **Runtime Odoo verification:** externally conducted representative install/upgrade tests; when feasible include runtime flows and browser/OWL tests. The offline static core remains independent of database/runtime Odoo.
4. **Behavioral migration limitations:** disclose that a successful static scan/parse/auto-fix does not certify database migrations, installed dependency graph, business logic, or end-user workflows.
5. **Desktop/commercial readiness (separate future initiative):** executable packaging, licensing/credit enforcement outside core, license/privacy/security testing, and approved optional AI data handling. None are in scope here.

## 19. Changes expressly **deferred**

- Full repository rewrite; microservices; third-party dependency injection framework; arbitrary plugin system.
- One class/file per rule; wholesale splitting `starter_rules.py` or Python/XML rewriters because of line count.
- Replacing source-preserving byte-span fixes with whole-file AST/XML serialization.
- Bulk-changing existing rule policies or automatically promoting semantic fixes to `SAFE_AUTO`.
- Generic multi-version rule-pack generation that enables untested source/target pairs.
- Batch rescan rewrite based only on reported ~280 ms for 50 XML findings.
- SQLite schema overhaul, Celery/Redis, remote databases, or generic cloud job infrastructure.
- Licensing/credits, strict module roster locking, desktop packaging, AI integration, or SaaS implementation within migration core.
- Removing dormant incident/domain classes without public API/usage review.

## 20. Standard task completion report (copy/paste)

```text
TASK ID:
BASELINE COMMIT / BRANCH / WORKTREE STATUS:
VERIFIED FILES & SYMBOLS (include discrepancies from audit):
ROOT CAUSE AND MINIMAL DESIGN DECISION:
FILES CHANGED:
BEFORE: failing regression/reproduction and observed result:
AFTER: observed behavior:
TESTS EXECUTED (exact commands and PASS/FAIL/SKIP):
SAFETY / REGRESSION CHECKS:
CONTRACT OR GOLDEN OUTPUT CHANGES (with approval):
UNRESOLVED RISKS / BLOCKERS:
REVERT METHOD:
READY FOR REVIEW: YES / NO
```

**Stop policy:** If acceptance criteria fail, source differs materially, an unsafe automatic edit becomes possible, or a manual finding starts producing an unapproved automatic patch, **STOP the affected task and report**. Never improvise a broader refactor to hide the failure.
