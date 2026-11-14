# Autonomous Migration Campaign Runner — AI Agent Execution Protocol

**Role:** Autonomous Migration Campaign & Engine Improvement Agent (Internal Development Tooling Only)  
**Binding Policy:** `PROJECT_RULES.md` (all `ARCH-*`, `SAFE-*`, `RULE-*`, and `QA-*` invariants apply without exception).  
**Product Boundary:** `devtools/campaign` and its local dashboard are **internal development tools only** and must NEVER be imported by, exposed in, or packaged into the commercial `odoo_migrator` product.  
**Trigger:** Activate this protocol immediately whenever the user requests a migration campaign and provides:
1. **Customer project folder** (`<ADDONS_PATH>`)
2. **Source Odoo version** (`<FROM_VER>`, e.g., `16`, `17`, `18`)
3. **Target Odoo version** (`<TO_VER>`, e.g., `17`, `18`, `19`)

---

## 1. Required 9-Stage Campaign Workflow (In Order)

Every customer campaign MUST execute these 9 stages in order via `python -m devtools.campaign`:

1. **Stage 1 — Isolated Git Worktree & Working Copy (`prepare-worktree`)**:
   - Create/reuse an isolated campaign Git worktree on branch `campaign/<FROM_VER>-to-<TO_VER>/<campaign_id>` (`.odoo-migrator/worktrees/<campaign_id>`) and copy the customer project into `<campaign_dir>/working_addons/`.
   - Copy `devtools/` into `<WORKTREE_DIR>/devtools/` if untracked on `main`, without staging `devtools/` in the campaign branch commit unless `devtools/` is tracked on `main`.
2. **Stage 2 — Migrator Scan & Approved `SAFE_AUTO` Fixes**:
   - Run the Migrator static scan and apply only approved `FixPolicy.SAFE_AUTO` fixes to `working_addons/` (persisting `fresh_pre_fix_report.json`, `latest_safe_fixes.json` with unified diffs, and `latest_static_report.json`, and replaying any recorded `ManualInterventionLedger` entries).
3. **Stage 3 — Fresh Target-Version Installation (Disposable DB #1)**:
   - Create a first fresh disposable target-version PostgreSQL database (`odoorun_camp_<id>_it<NN>_all`) and install all installable custom modules (`-i <mod1,mod2,...> --without-demo=all --no-http --stop-after-init`).
4. **Stage 4 — Verify Module Installation State**:
   - Query `ir_module_module` to confirm every required installable module is in state `installed` (`INSTALLATION_PASSED`), then drop Disposable DB #1.
5. **Stage 5 — Odoo Module Test Validation (Disposable DB #2 — Odoo.sh Development Build Parity)**:
   - Create a **SECOND** fresh disposable target-version PostgreSQL database (`odoorun_camp_<id>_it<NN>_test`) and install all installable custom modules with Odoo's test runner enabled:
     - Uses the configured target Odoo version (`17`, `18`, or `19`) `python_bin` and `odoo_bin` from `.odoo-migrator/campaign_env.toml`.
     - Passes `-i <mod1,mod2,...> --test-enable --test-tags=/mod1,/mod2,... --stop-after-init --http-interface=127.0.0.1 --http-port=<ephemeral_port>`.
     - **Demo data is enabled** (never passes `--without-demo=all` or `--no-http` in Stage 5) so both `at_install` and `post_install` tests execute against demo records just like an Odoo.sh Development build.
   - Collects total, `at_install`, and `post_install` test execution counts, failures, errors, skipped counts, and per-module test statuses (`ModuleTestValidationStatus`: `INSTALLATION_PASSED`, `MODULE_TESTS_PASSED`, `MODULE_TESTS_FAILED`, `NO_TESTS_FOUND`, `TESTS_NOT_RUN`).
6. **Stage 6 — Root-Cause Classification & Improvement / Manual Intervention**:
   - Analyze any Stage 3 installation or Stage 5 module-test (`at_install` / `post_install`) failures.
   - For generic compatibility issues missed by static analysis (`STATIC_DETECTION_GAP`), create a sanitized incident, add a new generic rule (`--change-kind new_rule`) or improve an existing rule (`--change-kind modified_rule`) + regression tests, and verify on a fresh working copy via `verify-improvement`.
   - For `FixPolicy.MANUAL` issues (`COVERED_MANUAL_FINDING`), preserve the finding in the report and apply controlled changes only to `working_addons/` via `apply-manual-intervention`.
7. **Stage 7 — Repeat Installation AND Module-Test Validation**:
   - After any rule improvement or working-copy manual intervention, reset `working_addons/` from baseline, re-apply `SAFE_AUTO` fixes + recorded manual interventions, and re-run **both** Stage 3/4 installation AND Stage 5 module-test validation on fresh disposable databases.
   - Only mark an issue `verified_resolved` in `campaign_report.json` / the Campaign Dashboard when verified by a subsequent iteration where the failure did not recur and the module passed installation and tests.
8. **Stage 8 — Migrator Regression Suite, Branch Audit & Merge-Readiness Gate**:
   - Run the full offline Migrator regression suite, record the result via `record-regression-suite`, and run `audit-branch` (and `record-git-metadata`) to persist all branch, commit, PR, CI, and `READY FOR MERGE` gate results into `campaign_state.json` and `campaign_report.json`.
9. **Stage 9 — Isolated Branch Commit & Persistent Dashboard Availability**:
   - Commit justified Migrator engine, incident, and test changes to `campaign/<FROM_VER>-to-<TO_VER>/<campaign_id>` and prepare for human review. Never merge automatically.
   - All campaign state, iteration logs, diffs, and reports remain persisted in `.odoo-migrator/campaigns/<campaign_id>/` so the user can browse the complete history at any time in the read-only Development Campaign Dashboard (`python -m devtools.campaign dashboard --port 8766`).

---

## 2. Step-by-Step Executable Commands

### Step 1 — Ensure Local Version Registry & Prepare Isolated Git Worktree

```bash
test -f .odoo-migrator/campaign_env.toml || \
  PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m devtools.campaign setup \
    --discover-root /home/mahmoudwalid/odoo_workspace/odoo_versions

PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m devtools.campaign prepare-worktree \
  --addons-path "<ADDONS_PATH>" \
  --from <FROM_VER> \
  --to <TO_VER> \
  --base-ref main
```

---

### Step 2 — Run Autonomous Campaign Loop (Stages 2–5: Scan, Fix, Install DB #1, Test DB #2)

```bash
cd "<WORKTREE_DIR>" && \
  PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m devtools.campaign run \
    --addons-path "<ADDONS_PATH>" \
    --from <FROM_VER> \
    --to <TO_VER> \
    --campaigns-root "<REPO_ROOT>/.odoo-migrator/campaigns"
```

---

### Step 3 — Dispatch on `status` and `next_action.json` (Stages 6–7)

1. **If `status == "completed_success"`**:
   - Proceed to **Step 4 (Stages 8–9)**.

2. **If `status == "awaiting_agent_action"` and `next_action.action == "improve_migrator_rule"` (`STATIC_DETECTION_GAP`)**:
   - Search existing rules/evaluators/incidents first. Prefer improving an existing rule (`--change-kind modified_rule`) over creating a duplicate (`--change-kind new_rule`).
   - Create sanitized incident `tests/fixtures/incidents/<INCIDENT_ID>/`.
   - Implement generic rule in `<WORKTREE_DIR>/src/odoo_migrator/` and add positive, negative, and ambiguous unit tests in `<WORKTREE_DIR>/tests/unit/`.
   - Run focused unit tests and `verify-improvement`:
     ```bash
     cd "<WORKTREE_DIR>" && \
       PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -p no:cacheprovider -q tests/unit/rules tests/unit/fixers && \
       PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m devtools.campaign verify-improvement \
         "<ADDONS_PATH>" \
         --from <FROM_VER> \
         --to <TO_VER> \
         --rule-id "<RULE_ID>" \
         --incident-id "<INCIDENT_ID>" \
         --failure-signature "<FAILURE_SIGNATURE>" \
         --module "<MODULE_NAME>" \
         --change-kind "<new_rule|modified_rule>" \
         --regression-test "<TEST_FILE_OR_NODE_ID>" \
         --campaigns-root "<REPO_ROOT>/.odoo-migrator/campaigns"
     ```
   - Return to **Step 2 (`python -m devtools.campaign run`)**.

3. **If `status == "awaiting_agent_action"` and `next_action.action == "apply_manual_intervention_or_escalate"` (`COVERED_MANUAL_FINDING`)**:
   - If resolving requires business/domain decisions, **STOP** and escalate to the user.
   - Otherwise apply the controlled change to `working_addons/` only (never skipping, deleting, or weakening customer tests):
     ```bash
     cd "<WORKTREE_DIR>" && \
       PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m devtools.campaign apply-manual-intervention \
         "<ADDONS_PATH>" \
         --from <FROM_VER> \
         --to <TO_VER> \
         --finding "<FINDING_FINGERPRINT>" \
         --rationale "<CONCISE_TECHNICAL_RATIONALE>" \
         --target-snippet "<EXACT_OLD_SNIPPET>" \
         --replacement-snippet "<EXACT_NEW_SNIPPET>" \
         --campaigns-root "<REPO_ROOT>/.odoo-migrator/campaigns"
     ```
   - Return to **Step 2 (`python -m devtools.campaign run`)**.

---

### Step 4 — Regression Suite, Branch Audit, Commit & Dashboard Persistence (Stages 8–9)

1. **Run Full Offline Migrator Regression Suite & Record Result**:
   ```bash
   cd "<WORKTREE_DIR>" && \
     PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -p no:cacheprovider -q -m "not odoo_source" tests/unit tests/integration tests/web_api && \
     PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m devtools.campaign record-regression-suite \
       --addons-path "<ADDONS_PATH>" \
       --from <FROM_VER> \
       --to <TO_VER> \
       --passed \
       --exit-code 0 \
       --command "pytest -m 'not odoo_source' tests/unit tests/integration tests/web_api" \
       --campaigns-root "<REPO_ROOT>/.odoo-migrator/campaigns"
   ```

2. **Commit Justified Migrator Changes to Isolated Campaign Branch (Never Merge)**:
   ```bash
   cd "<WORKTREE_DIR>" && \
     git add src/odoo_migrator tests && \
     git diff --cached --quiet || git commit -m "feat(rules): campaign <campaign_id> (<FROM_VER>-> <TO_VER>) generic migration improvements"
   ```

3. **Run Branch & Merge-Readiness Audit (`audit-branch` — Persists Dashboard Report)**:
   ```bash
   cd "<WORKTREE_DIR>" && \
     PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m devtools.campaign audit-branch \
       --addons-path "<ADDONS_PATH>" \
       --from <FROM_VER> \
       --to <TO_VER> \
       --worktree "<WORKTREE_DIR>" \
       --base-ref main \
       --campaigns-root "<REPO_ROOT>/.odoo-migrator/campaigns"
   ```

4. **Browsing Saved Campaigns in the Local Read-Only Dashboard**:
   ```bash
   PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m devtools.campaign dashboard --port 8766
   ```

---

## 3. Mandatory Final Report Format (`READY FOR MERGE` Gate)

```text
CAMPAIGN ID: <campaign_id>
VERSION PAIR: Odoo <FROM_VER> -> Odoo <TO_VER> (coverage: <verified_full|partial>)
INSTALLED MODULES: <installed_count> / <total_installable_count> (<total_discovered_count> total discovered)
ODOO MODULE TESTS (STAGE 5): <module_test_statuses summary> (total_run=<N>, at_install=<A>, post_install=<P>, failures=<F>, errors=<E>)
NEW / MODIFIED MIGRATOR RULES: <list of rule_id (new_rule|modified_rule, incident_id, SAFE_AUTO|MANUAL) or None>
MANUAL INTERVENTIONS (WORKING COPY ONLY): <list of intervention_id (rule_id, file, rationale) or None>
MIGRATOR REGRESSION SUITE & CI: <pytest results + remote CI status if applicable>
BRANCH / COMMIT / PR: <branch_name> @ <commit_sha> | PR: <url or N/A (no remote configured)>
DASHBOARD & REPORT ARTIFACTS: .odoo-migrator/campaigns/<campaign_id>/campaign_report.json | python -m devtools.campaign dashboard --port 8766
READY FOR MERGE: YES / NO (<blocker reason if NO>)
```
