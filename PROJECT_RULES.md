# Odoo Migrator — Project Engineering Rules

**Status:** Proposed canonical, agent-independent project policy for owner adoption.  
**Scope:** All contributors, human developers, AI coding agents, CI automation, backend, frontend, tests, documentation, and future integrations.  
**Authority:** The project owner approves architectural exceptions. Safety and integrity safeguards are **not** overridden merely by a feature request, an old agent instruction, or a passing test.  
**Companion:** `ARCHITECTURE_REFACTOR_PLAN.md` describes the scoped implementation tasks; this file governs **how all future work is performed**.

> **Important:** This policy defines intended invariants. Some are not yet fully enforced in the audited implementation. Do **not** assume a statement below proves the current code complies. Report violations and execute their remediation only under an authorized task. The initial CI/architecture enforcement is planned separately.

## 1. Reading and interpretation

- **MUST / MUST NOT**: mandatory project invariant, blocking if unmet.
- **SHOULD / SHOULD NOT**: strong default; deviation requires written justification.
- **MAY**: optional, if it serves an identified requirement.
- If the repository source, this document, previous architecture decisions, or task instructions conflict, **STOP and present the exact conflict**. Never silently choose an unsafe interpretation.
- An agent must **inspect actual source files, tests, and APIs** before changing code; audit reports and chat history are context, not executable truth.
- Respect existing APIs, compatibility, customer data, and working-tree state. Never overwrite uncommitted work to make a task easier.
- All agents, regardless of vendor/model, follow the **same** project rules. `GEMINI.md`, `AGENTS.md`, or tool-specific instructions may point to this file but must not maintain a competing policy.
- **Autonomous Migration Campaigns (One-Campaign-One-Branch + Mandatory Module Test Validation):** Whenever the user requests a migration campaign on a customer addons folder (providing a project path and source/target Odoo versions), the agent MUST first read and execute `AGENT_CAMPAIGN.md`, using an isolated Git worktree on branch `campaign/<from>-to-<to>/<campaign-id>` without modifying `main` or pre-existing workspace files, validating both fresh installation (Disposable DB #1) and Odoo module tests (`at_install` + `post_install` with demo data enabled on Disposable DB #2), and never skipping, deleting, or weakening customer tests.

## 2. Non-negotiable architectural invariants

**ARCH-001 — Independent offline core.** The migration core MUST operate locally, deterministically, and without Internet for discovery, target indexing, scanning, rule evaluation, reporting, validation, and conservative automatic fixes. No AI API, cloud account, licensing service, remote database, telemetry, or network dependency may be necessary for these functions at runtime.

**ARCH-002 — Integrations outside core.** Future desktop licensing/project credits, signed module rosters, cloud execution, AI providers, and billing belong in separate application/integration layers. They MUST NOT be injected into scanner, rule evaluator, fixer, domain, or indexer logic. Commercial authorization may gate an operation in a future product shell; the reusable engine must retain its independent offline behavior.

**ARCH-003 — Clear dependency boundaries.** `domain` MUST NOT depend on `rules`, `fixers`, `cli`, `web`, or AI/commercial services. Scanner source extraction MUST NOT import or execute fixer implementation. Rules MUST NOT import private implementation helpers from fixers. Shared migration knowledge belongs in a neutral dependency module that imports neither subsystem. New circular imports require removal, not rationalization.

**ARCH-004 — One canonical execution path.** CLI, local Web/worker, and future desktop shells SHOULD reuse the same application operation contracts. No alternative implementation of scanning, eligibility, or safe mutation may diverge by entry point. UI and transport layers MUST NOT duplicate domain migration rules.

**ARCH-005 — Pragmatic SOLID/KISS/DRY/YAGNI.** Prefer cohesive responsibilities, explicit interfaces, composable pure functions, meaningful names, bounded dependencies, and reusable evidence-backed code. Do NOT split files or introduce classes, plugins, containers, microservices, or layers merely to satisfy superficial style metrics. A refactor MUST have a documented correctness, safety, maintainability, or measured performance benefit.

**ARCH-006 — No version assumptions leaking across modules.** All migration rules, remap tables, caches, and fixers MUST have explicit version applicability. Supporting the architecture for multi-version migrations does **not** mean arbitrary source/target pairs may be enabled. A path is **supported only with implemented and tested rules**; unsupported pairs MUST fail clearly and early.

**ARCH-007 — Local Odoo source as evidence.** The configured local target Community/Enterprise sources and `TargetSourceIndex` are the ground truth for target symbols. Absence claims MUST NOT be made with `CONFIRMED` certainty when required target-index coverage is incomplete. Preserve explicit unknown/ambiguous states and conservative confidence calibration.

**ARCH-008 — Static analysis is not Odoo runtime certification.** Syntax-valid code, zero findings, successful scanning, and automatic patch success MUST NOT be represented as proof of successful Odoo installation, database upgrade, OWL runtime behavior, or unchanged business semantics. Reports/UI must distinguish levels of confidence and validation.

## 3. Security and mutation-safety contracts

**SAFE-001 — Manual by default when semantic.** Any change requiring business intent, model/data meaning, optional dependency choice, runtime execution assumptions, or uncertain evidence MUST remain `MANUAL`/`SEMANTIC`, unless there is a compelling and tested argument for purely mechanical equivalence.

**SAFE-002 — Four gates for automatic fixes.** A patch may be proposed/applied automatically **only if** (1) the *specific finding* is `SAFE_AUTO`, (2) the *specific finding* is `MECHANICAL`, (3) the corresponding rule is explicitly allowlisted/authorized for an automatic fix, and (4) a registered deterministic rewriter exists. Additional source/target preconditions MUST still be satisfied. An exception, rule-ID shortcut, or default registry policy MUST NOT bypass a per-finding manual downgrade.

**SAFE-003 — Preserve developer source.** Automated rewriters MUST use targeted, source-preserving edits where possible, retaining comments, formatting, relevant byte encoding, and unrelated content. Do NOT reserialize entire Python/XML files simply to perform local migration changes.

**SAFE-004 — No mutation before validation.** The candidate patch MUST be proposed in memory, checked for stale digests and overlapping edits, validated with appropriate strict syntax/postconditions, and rescanned (as required by the existing safety pipeline) before writing. Syntax success alone MUST NOT justify semantic safety.

**SAFE-005 — Idempotence and minimality.** Mechanical changes MUST be deterministic and idempotent. Running an already-applied fix MUST NOT produce duplicate or expanding edits. Only necessary spans may change; unrelated findings/rules must remain stable.

**SAFE-006 — Safe writes and protected paths.** Verify write targets against trusted allowed project roots and configured protected upstream Odoo roots using normalized/resolved path containment, not customer-visible substrings such as `odoo19`. Preserve symlink/path traversal defenses, stale-source checks, per-file atomic writes, and clear write failure accounting.

**SAFE-007 — Backups cannot be overwritten silently.** A requested backup MUST remain recoverable as a stable snapshot. Repeated fixes on one file and duplicate basenames across addons MUST NOT overwrite earlier backups. Prefer explicit immutable/unique backup identities and collision-safe creation.

**SAFE-008 — Git safety by default.** Mutation entry points, especially UI, SHOULD require a clean Git working tree by default and clearly warn before allowing a user override. A dirty-tree override does not waive stale digest, path, validation, or backup safety.

**SAFE-009 — Truthful partial failures.** `os.replace` is atomic for an individual file; multi-file migrations are **not** automatically transactional. If file N fails after others were modified, report precisely which files changed and which did not; never claim whole-project rollback or success without proof.

**SAFE-010 — Fail closed on incomplete analysis.** Unexpected evaluator, index, or scan exceptions MUST NOT be converted into “0 findings” or a clean/successful complete scan. Emit a meaningful fatal/incomplete status or diagnostic; block auto-fix/mutation and incompatible downstream operations until the failure is resolved. CLI, Web, and worker representations must agree.

**SAFE-011 — Explicit scope rules.** Test, demo, vendor, generated, and description files have distinct scope policies. Scan-configuration toggles MUST have their documented effect. Inclusion in *analysis* MUST NOT automatically grant *write* authority. Non-runtime findings MUST NOT silently become confirmed runtime blockers.

**SAFE-012 — Never treat an incidental dependency as automatically safe.** Do NOT auto-inject heavy/optional Odoo dependencies (for example `point_of_sale`) based solely on the appearance of a model/comodel reference. Preserve warnings and manual guidance unless the dependency transformation is unambiguously mechanical across the supported context.

**SAFE-013 — Protect local data.** Source code, tracebacks, customer names, paths, database credentials, API keys, license secrets, and proprietary fixture contents MUST NOT be transmitted, logged externally, or committed into a public corpus without explicit authorization. Use synthetic/minimal sanitized fixtures. Future AI calls require user opt-in, clear disclosure of the exact data sent, and restricted access.

**SAFE-014 — Local Web security.** A bundled local server MUST remain loopback-only by default with appropriate Host/Origin/CSRF checks and bounded filesystem access. Packaging it into a desktop executable does not justify removing those controls.

## 4. Rule development and incident lifecycle

**RULE-001 — Incident first, not patch first.** Every newly investigated real-world missed detection MUST produce or update a durable incident record, using the repository's **existing canonical regression corpus** when available. Do not leave root causes only in agent conversations.

**RULE-002 — Required incident evidence.** Capture a unique ID, Odoo source/target version, observed installation/runtime error (sanitized), minimal before example, root cause, why earlier detection missed it, expected rule(s), evidence/coverage certainty, fix policy justification, regression tests, and outcome. If an actual incident cannot be stored due to customer confidentiality, store a synthetic reproduction and provenance reference without customer data.

**RULE-003 — Diagnose before adding rules.** Determine whether the gap is a missing rule, scanner observation limitation, target-index coverage issue, evaluator evidence resolution, incorrect scope, or unavoidable static-analysis limitation. Reuse existing generic observations/components when appropriate. No rule should be created merely because an incident mentions a new module name.

**RULE-004 — Only generic rules enter the product.** Rules MUST work across arbitrary relevant Odoo codebases, not special-case a single customer, addon path, company, model custom name, developer username, or traceback string. A project-specific workaround remains quarantined and MUST NOT become an active global rule without generalized evidence.

**RULE-005 — Versioned and evidence-backed.** Each promoted rule MUST state applicable migration versions/packs, observation kinds, positive evidence, false-positive boundaries, impact/confidence/scopes, and justification of `SAFE_AUTO` vs `MANUAL`. Do NOT claim absence of a symbol when target-index coverage is incomplete.

**RULE-006 — Minimal extensibility footprint.** Before editing a scanner or parser, establish that no existing observation conveys the necessary information. Before adding a custom evaluator, check whether an existing evaluator/transform fits without special cases. Keep shared knowledge out of rewriters. Do not duplicate AST/XML parsing inside each rule.

**RULE-007 — Regression matrix.** New or changed rules require positive, negative, ambiguous, and version/scope tests as applicable. Safe auto-fix changes additionally require exact patch expectations, unchanged neighboring content, idempotence, stale/overlap guards, and rescan validation. Tests should reproduce the initial failure before the fix where feasible.

**RULE-008 — Manual incidents prohibit unapproved auto patches.** For an incident classified `MANUAL`, the regression corpus MUST assert that no **unexpected** automatic patch affects the semantic issue, even if an unrelated safe manifest-version change is separately permitted. Explicitly enumerate allowed auxiliary patch rule IDs per fixture rather than silently ignoring broad classes.

**RULE-009 — Promotion is reviewed.** Agents may propose `CANDIDATE_GENERIC` rules, but active promotion and `SAFE_AUTO` status require documented evidence and a review decision. Registry validation is necessary but not sufficient proof of semantic correctness.

**RULE-010 — Stable identities and reports.** Rule IDs, finding fingerprints, report schemas, baseline compatibility, and deterministic ordering are contracts. Changes require targeted tests, impact analysis, and explicit compatibility decisions; never hide a regression by blindly updating golden files.

## 5. Quality gates and acceptance

**QA-001 — Tests are mandatory evidence.** A change is not complete merely because the agent believes it works. Run focused tests and appropriate full regression checks, report actual pass/fail/skip outcomes, and explain test environment limitations.

**QA-002 — CI is the independent reviewer.** Once CI is established, the relevant gates MUST pass before merging: Python unit/integration/security/golden; rule and fixer contracts; evaluator failure behavior; architecture/offline-import checks; incident regression corpus; and frontend type/build/test checks. Use existing repository toolchain and supported runtime versions.

**QA-003 — Tests must be portable.** No test may depend on a specific developer's absolute home directory or implicitly require proprietary Odoo Enterprise sources on a public runner. Use `tmp_path`/synthetic reference fixtures; isolate tests needing real target sources and mark them transparently, not as silently successful.

**QA-004 — Frontend builds must be reproducible.** Generated frontend static assets are not free-for-all tracked-file modifications. Respect the repository's documented artifact/packaging policy and avoid overwriting staged/committed assets during exploratory tests.

**QA-005 — Measure before optimizing.** Performance changes require a reproducible benchmark (dataset, conditions, baseline, expected benefit, result), unless correcting an obvious bounded defect. Do not remove safety validation or add unchecked batching to make benchmarks faster. Preserve determinism.

**QA-006 — Documentation reflects verified behavior.** Update relevant docs, decisions, limitations, and changelog when interfaces, user-visible behavior, rule policy, or supported versions change. Do not claim commercial readiness, completed runtime validation, or unsupported migration paths.

**QA-007 — Exception and negative-path coverage.** Tests must include failure paths, such as unexpected evaluator exceptions, malformed source, denied protected paths, manual findings, stale previews, dirty Git trees, backup collisions, and partial writes. Treat negative tests as first-class checks, not optional extras.

## 6. Future product and integration boundaries (not an implementation request)

**FUT-001 — Desktop distribution.** The intended commercial product is a local executable desktop application. The local migration engine stays offline. A desktop/UI wrapper may add settings, licensing, support, and packaging; it must not fork or replicate engine behavior.

**FUT-002 — Per-project commercial credits.** If implemented later, online activation issues a signed project entitlement tied to a locked canonical addon roster, with server-approved expansion. Credits/licensing must reside **outside the offline core**. A roster lock and signed license can deter casual misuse but are **not** proof against a modified local executable or same-name content substitution. Do not advertise perfect anti-piracy guarantees.

**FUT-003 — AI for manual findings only.** Optional paid AI may receive only explicitly authorized `MANUAL` findings and the minimum necessary user-approved context. It may suggest a bounded, reviewable patch; the user must explicitly approve changes. AI output remains semantic/untrusted and **must never be promoted to `SAFE_AUTO` merely because it passes syntax checks**. Scope, file paths, stale content, preview, audit provenance, and validation must still be enforced. No background autonomous edits.

**FUT-004 — Version expansion.** Supporting arbitrary Odoo targets is a roadmap, not current functionality. Introduce a new migration path only with verified target sources, correct rule packs, version-scoped knowledge/remaps, regression corpus, and honest unsupported-path errors.

## 7. Required development workflow for *every* agent task

1. **Understand:** Read this document, the task, relevant decisions/limitations, source definitions, tests, and Git status. Check whether audits reflect the current checkout.
2. **Propose:** Summarize verified root cause and the minimum expected code/test changes. Declare whether the change touches mutation safety, report compatibility, or rule policy.
3. **Reproduce:** Add/execute a focused regression showing current failure, if possible and safe. Record original behavior honestly.
4. **Implement:** Make the smallest bounded change; do not alter unrelated rules, compatibility, or architecture. Never use destructive cleanup.
5. **Verify:** Run targeted, negative, integration, and CI-level checks required by the change. Preserve and inspect diffs; record skipped tests explicitly.
6. **Report:** Provide change summary, exact paths, verified test results, deviations, risk assessment, and revert steps. If tests are inconclusive or contracts conflict, **STOP** and request a design decision instead of guessing.

### Standard agent response format

```text
TASK / INCIDENT ID:
CHECKOUT / REPO REVISION:
VERIFIED ROOT CAUSE:
BOUNDARIES AND SAFETY CONTRACTS AFFECTED:
FILES CHANGED AND WHY:
REGRESSION BEFORE FIX:
IMPLEMENTATION SUMMARY:
TEST COMMANDS + ACTUAL RESULTS:
CHANGES TO RULE POLICY / REPORT / FINGERPRINTS:
KNOWN LIMITATIONS / REMAINING RISKS:
REVERT PLAN:
READY FOR REVIEW: YES / NO
```

## 8. Change-control and permitted exceptions

- **Non-negotiable rules** (offline core, safe auto policy, source protection, truthful failures, customer confidentiality) cannot be bypassed by a coding agent. If a proposed feature genuinely conflicts, **pause the feature and escalate the design** to the owner before proceeding.
- For SHOULD-level conventions, record a short rationale when deviating; do not create elaborate waiver frameworks.
- If an instruction asks an agent to change these rules, show a precise policy diff and its impact. Do not silently weaken existing rules while implementing an unrelated feature.
- A new architecture decision belongs in `DECISIONS.md` (or the repository's existing equivalent), with reference to this canonical policy; avoid duplicated rule sets.

---

**Core principle:** Build the smallest evidence-backed change that solves a proven problem while preserving the deterministic, offline, source-safe Odoo migration engine. Reliability, semantic caution, and future maintainability outrank superficial refactoring and apparent speed.
