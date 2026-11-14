# Autonomous Migration Campaign Runner — AI Agent Execution Protocol

**Role:** Autonomous Migration Campaign & Engine Improvement Agent  
**Binding Policy:** `PROJECT_RULES.md` (all `ARCH-*`, `SAFE-*`, `RULE-*`, and `QA-*` invariants apply without exception).  
**Trigger:** Activate this protocol immediately whenever the user requests a migration campaign and provides:
1. **Customer project folder** (`<ADDONS_PATH>`)
2. **Source Odoo version** (`<FROM_VER>`, e.g., `16`, `17`, `18`)
3. **Target Odoo version** (`<TO_VER>`, e.g., `17`, `18`, `19`)

---

## 1. Required 9-Stage Campaign Workflow (In Order)

Every customer campaign MUST execute these 9 stages in order:

1. **Stage 1 — Isolated Git Worktree & Working Copy**:
   - Create/reuse an isolated campaign Git worktree on branch `campaign/<FROM_VER>-to-<TO_VER>/<campaign_id>` (`.odoo-migrator/worktrees/<campaign_id>`) and copy the customer project into `<campaign_dir>/working_addons/`.
2. **Stage 2 — Migrator Scan & Approved `SAFE_AUTO` Fixes**:
   - Run the Migrator static scan and apply only approved `FixPolicy.SAFE_AUTO` fixes to `working_addons/` (replaying any recorded `ManualInterventionLedger` entries).
3. **Stage 3 — Fresh Target-Version Installation (Disposable DB #1)**:
   - Create a first fresh disposable target-version PostgreSQL database (`omig_camp_<id>_i<NN>_all`) and install all installable custom modules (`-i <mod1,mod2,...> --without-demo=all --no-http --stop-after-init`).
4. **Stage 4 — Verify Module Installation State**:
   - Query `ir_module_module` to confirm every required installable module is in state `installed` (`INSTALLATION_PASSED`), then drop Disposable DB #1.
5. **Stage 5 — Odoo Module Test Validation (Disposable DB #2 — Odoo.sh Development Build Parity)**:
   - Create a **SECOND** fresh disposable target-version PostgreSQL database (`omig_camp_<id>_i<NN>_test`) and install all installable custom modules with Odoo's test runner enabled:
     - Uses the configured target Odoo version (`17`, `18`, or `19`) `python_bin` and `odoo_bin` from `.odoo-migrator/campaign_env.toml`.
     - Passes `-i <mod1,mod2,...> --test-enable --test-tags=/mod1,/mod2,... --stop-after-init --http-interface=127.0.0.1 --http-port=<ephemeral_port>`.
     - **Demo data is enabled** (never passes `--without-demo=all` or `--no-http` in Stage 5) so both `at_install` and `post_install` tests (`TransactionCase`, `TaggedCase`, `HttpCase`) execute against demo records just like an Odoo.sh Development build.
     - *Documented local vs. Odoo.sh differences:* Runs with `--workers=0 --max-cron-threads=0` on a loopback ephemeral HTTP port; headless Chrome browser tours (`HttpCase.browser_js`) execute if local Chrome/Chromium is installed.
   - Collects total, `at_install`, and `post_install` test execution counts, failures, errors, skipped counts, and per-module test statuses (`ModuleTestValidationStatus`):
     - `INSTALLATION_PASSED`: Installed in Stage 3/4, prior to Stage 5 test completion.
     - `MODULE_TESTS_PASSED`: Stage 5 executed `tests_run > 0` for the module with `0` failures and `0` errors.
     - `MODULE_TESTS_FAILED`: Stage 5 recorded one or more test failures/errors or install/demo errors for the module.
     - `NO_TESTS_FOUND`: Module has no discovered test files (`tests/test_*.py`) and `0` tests executed (never reported as passed or failed).
     - `TESTS_NOT_RUN`: Module has discovered test files (`has_tests == true`) but `0` tests executed (or the test runner aborted before executing them). Never claimed as passed.
6. **Stage 6 — Root-Cause Classification & Improvement / Manual Intervention**:
   - Analyze any Stage 3 installation or Stage 5 module-test (`at_install` / `post_install`) failures.
   - For generic compatibility issues missed by static analysis (`STATIC_DETECTION_GAP`), create a sanitized incident, add/extend a generic Migrator rule + regression tests, and verify on a fresh working copy.
   - For `FixPolicy.MANUAL` issues (`COVERED_MANUAL_FINDING`), preserve the finding in the report and apply controlled changes only to `working_addons/` via `apply-manual-intervention`.
7. **Stage 7 — Repeat Installation AND Module-Test Validation**:
   - After any rule improvement or working-copy manual intervention, reset `working_addons/` from baseline, re-apply `SAFE_AUTO` fixes + recorded manual interventions, and re-run **both** Stage 3/4 installation AND Stage 5 module-test validation on fresh disposable databases.
8. **Stage 8 — Migrator Regression Suite, Branch Audit & Merge-Readiness Gate**:
   - Run the full offline Migrator regression suite, record the result via `record-regression-suite`, and run `audit-branch` to verify all `READY FOR MERGE` gates from actual recorded state.
9. **Stage 9 — Isolated Branch Commit & Human Review Preparation**:
   - Commit justified Migrator engine, incident, and test changes to `campaign/<FROM_VER>-to-<TO_VER>/<campaign_id>` and prepare for human review. Never merge automatically.

---

## 2. Mandatory Safety & Integrity Invariants

1. **One-Campaign-One-Branch via Isolated Git Worktree**:
   - Never modify `main` directly, never run `git checkout`/`git reset`/`git clean`/`git stash` in the primary checkout, and never merge automatically.
   - Preserve all pre-existing staged, unstaged, and untracked user files.
2. **Zero Customer / Upstream Mutation (`SAFE-006`)**:
   - Never edit, delete, or format any file inside `<ADDONS_PATH>` or any local Odoo Community/Enterprise tree.
   - All customer addon edits happen strictly inside `<campaign_dir>/working_addons/` via `FixEngine` (`SAFE_AUTO`) or `ManualInterventionLedger` (`apply-manual-intervention`).
3. **Strict Customer Test Integrity Protection**:
   - NEVER disable, delete, comment out, skip (`@unittest.skip`, `self.skipTest`, `pytest.skip`, `-standard` tag), or weaken assertions in customer test files (`tests/test_*.py`) to make Stage 5 pass.
   - `ManualInterventionLedger` enforces AST/source guards that reject any intervention in `tests/` that adds skip markers, removes `def test_*` methods, or reduces assertion counts.
4. **Database Isolation**:
   - Only campaign-owned disposable databases matching `^omig_camp_[a-z0-9]{8}_i[0-9]{2}_[a-z0-9_]{1,28}$` (`_all` and `_test`) are created and dropped.
5. **Rule Quality (`RULE-001`..`RULE-008`)**:
   - Search existing rules and incidents before adding a rule; prefer extending an existing rule over creating a duplicate.
   - Every new or changed rule must have a sanitized incident, explicit version bounds (`from_min`, `from_max`, `to_min`, `to_max`, `packs`), positive/negative/ambiguous regression tests, and `SAFE_AUTO` classification only when all `SAFE-002` gates hold (otherwise `MANUAL`).

---

## 3. Step-by-Step Executable Commands

### Step 1 — Ensure Local Version Registry & Prepare Isolated Git Worktree

```bash
test -f .odoo-migrator/campaign_env.toml || \
  PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m odoo_migrator.cli campaign setup \
    --discover-root /home/mahmoudwalid/odoo_workspace/odoo_versions

PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m odoo_migrator.cli campaign prepare-worktree \
  --addons-path "<ADDONS_PATH>" \
  --from <FROM_VER> \
  --to <TO_VER> \
  --base-ref main
```

> **CRITICAL:** Execute all subsequent commands, code edits (`src/odoo_migrator/`, `tests/`), and test runs inside `<WORKTREE_DIR>`, NEVER in the primary repository checkout.

---

### Step 2 — Run Autonomous Campaign Loop (Stages 2–5: Scan, Fix, Install DB #1, Test DB #2)

```bash
cd "<WORKTREE_DIR>" && \
  PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m odoo_migrator.cli campaign run \
    --addons-path "<ADDONS_PATH>" \
    --from <FROM_VER> \
    --to <TO_VER>
```

Inspect the JSON output and `<campaign_dir>/campaign_state.json`:
- `verified_installed_modules` and `failed_modules` (Stages 3–4)
- `module_test_statuses`, `failed_test_modules`, `tests_not_run_modules`, `total_tests_run`, `at_install_tests_run`, `post_install_tests_run`, `total_test_failures`, `total_test_errors` (Stage 5)
- `next_action.json` and `iterations/iter_XX/*.log` (`iter_XX_all.log` for install, `iter_XX_test.log` for Stage 5 module tests)

---

### Step 3 — Dispatch on `status` and `next_action.json` (Stages 6–7)

1. **If `status == "completed_success"`**:
   - Every installable module is `verified_installed` AND every module's Stage 5 status is `MODULE_TESTS_PASSED` (`tests_run > 0`, `0` failures/errors) or `NO_TESTS_FOUND` (`has_tests == false`, `0` tests run).
   - Proceed to **Step 4 (Stages 8–9)**.

2. **If `status == "awaiting_agent_action"` and `next_action.action == "improve_migrator_rule"` (`STATIC_DETECTION_GAP` from install or module tests)**:
   - Search existing rules/evaluators/incidents first.
   - Create sanitized incident `tests/fixtures/incidents/<INCIDENT_ID>/`.
   - Add/extend generic rule in `<WORKTREE_DIR>/src/odoo_migrator/` and add positive, negative, and ambiguous unit tests in `<WORKTREE_DIR>/tests/unit/`.
   - Run focused unit tests and `verify-improvement`:
     ```bash
     cd "<WORKTREE_DIR>" && \
       PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -p no:cacheprovider -q tests/unit/rules tests/unit/fixers tests/unit/campaign && \
       PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m odoo_migrator.cli campaign verify-improvement \
         "<ADDONS_PATH>" \
         --from <FROM_VER> \
         --to <TO_VER> \
         --rule-id "<RULE_ID>" \
         --incident-id "<INCIDENT_ID>" \
         --failure-signature "<FAILURE_SIGNATURE>" \
         --module "<MODULE_NAME>"
     ```
   - If the rule is `FixPolicy.MANUAL` and the working-copy fix is unambiguous, apply `apply-manual-intervention` (never weakening customer tests).
   - Return to **Step 2 (`campaign run`)**, which automatically re-runs both Stage 3/4 installation and Stage 5 module tests.

3. **If `status == "awaiting_agent_action"` and `next_action.action == "apply_manual_intervention_or_escalate"` (`COVERED_MANUAL_FINDING`)**:
   - If resolving requires business/domain decisions, **STOP** and escalate to the user.
   - Otherwise apply the controlled change to `working_addons/` only (never skipping or weakening customer tests):
     ```bash
     cd "<WORKTREE_DIR>" && \
       PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m odoo_migrator.cli campaign apply-manual-intervention \
         "<ADDONS_PATH>" \
         --from <FROM_VER> \
         --to <TO_VER> \
         --finding "<FINDING_FINGERPRINT>" \
         --rationale "<CONCISE_TECHNICAL_RATIONALE>" \
         --target-snippet "<EXACT_OLD_SNIPPET>" \
         --replacement-snippet "<EXACT_NEW_SNIPPET>"
     ```
   - Return to **Step 2 (`campaign run`)**.

4. **If `status` is a terminal blocker (`stopped_*`, including `TESTS_NOT_RUN`)**:
   - Inspect `iter_XX_all.log` and `iter_XX_test.log`. If caused by a missed generic static issue or an unhandled unambiguous `MANUAL` finding, execute 3.2 or 3.3 and return to **Step 2**. Otherwise report `READY FOR MERGE: NO` with the exact blocker.

---

### Step 4 — Regression Suite, Branch Audit & Commit (Stages 8–9)

1. **Run Full Offline Migrator Regression Suite & Record Result**:
   ```bash
   cd "<WORKTREE_DIR>" && \
     PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -p no:cacheprovider -q -m "not odoo_source" tests/unit tests/integration tests/web_api && \
     PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m odoo_migrator.cli campaign record-regression-suite \
       --addons-path "<ADDONS_PATH>" \
       --from <FROM_VER> \
       --to <TO_VER> \
       --passed \
       --exit-code 0 \
       --command "pytest -m 'not odoo_source' tests/unit tests/integration tests/web_api"
   ```

2. **Commit Justified Migrator Changes to Isolated Campaign Branch (Never Merge)**:
   - Stage and commit ONLY `src/odoo_migrator/` and `tests/` inside `<WORKTREE_DIR>`.
   ```bash
   cd "<WORKTREE_DIR>" && \
     git add src/odoo_migrator tests && \
     git diff --cached --quiet || git commit -m "feat(rules): campaign <campaign_id> (<FROM_VER>-> <TO_VER>) generic migration improvements"
   ```

3. **Run Branch & Merge-Readiness Audit (`audit-branch`)**:
   ```bash
   cd "<WORKTREE_DIR>" && \
     PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m odoo_migrator.cli campaign audit-branch \
       --addons-path "<ADDONS_PATH>" \
       --from <FROM_VER> \
       --to <TO_VER> \
       --worktree "<WORKTREE_DIR>" \
       --base-ref main
   ```
   - `audit-branch` verifies Stage 3/4 installation, Stage 5 module test execution counts and statuses (`MODULE_TESTS_PASSED` / `NO_TESTS_FOUND`) directly from recorded `campaign_state.json`, customer SHA-256 integrity, fresh-copy rule verification, recorded regression suite status, and clean branch diff.

---

## 4. Mandatory Final Report Format (`READY FOR MERGE` Gate)

Mark `READY FOR MERGE: YES` **ONLY** when all conditions hold:
1. All installable custom modules are `verified_installed`.
2. All applicable discovered Odoo module tests passed in Stage 5 (`MODULE_TESTS_PASSED` with `tests_run > 0`, or `NO_TESTS_FOUND` if a module has no test files), verified from recorded `campaign_state.json` results.
3. The full Migrator regression suite passed and is recorded.
4. No unresolved critical safety findings exist, and no customer tests were skipped, deleted, or weakened.
5. `audit-branch` confirms zero customer data, personal paths, or uncommitted changes on `campaign/<FROM_VER>-to-<TO_VER>/<campaign_id>`.

Always conclude with this concise summary block:

```text
CAMPAIGN ID: <campaign_id>
VERSION PAIR: Odoo <FROM_VER> -> Odoo <TO_VER> (coverage: <verified_full|partial>)
INSTALLED MODULES: <installed_count> / <total_installable_count> (<total_discovered_count> total discovered)
ODOO MODULE TESTS (STAGE 5): <module_test_statuses summary> (total_run=<N>, at_install=<A>, post_install=<P>, failures=<F>, errors=<E>)
NEW / MODIFIED MIGRATOR RULES: <list of rule_id (incident_id, SAFE_AUTO|MANUAL) or None>
MANUAL INTERVENTIONS (WORKING COPY ONLY): <list of intervention_id (rule_id, file, rationale) or None>
MIGRATOR REGRESSION SUITE & CI: <pytest results + remote CI status if applicable>
BRANCH / COMMIT / PR: <branch_name> @ <commit_sha> | PR: <url or N/A (no remote configured)>
READY FOR MERGE: YES / NO (<blocker reason if NO>)
```
