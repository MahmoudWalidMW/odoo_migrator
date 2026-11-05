# Odoo Migrator

Deterministic offline migration assistant for Odoo custom addons.
Targeting **Odoo 16 -> Odoo 19** migrations.

## Overview

`odoo-migrator` is a standalone, offline static analysis and automated migration tool designed for Odoo custom modules. It inspects Python, XML, JavaScript, and manifest files against a locally indexed target Odoo 19 source tree to identify migration blockers, compatibility breaks, and safe automated fixes.

## Key Capabilities

- **100% Offline Execution**: Zero external network or registry calls during runtime.
- **Local Target Source Truth**: Uses local Odoo 19 Community and Enterprise source trees as ground truth rather than guesswork.
- **High Signal-to-Noise Ratio**: Classifies findings into 9 canonical report groups, clearly isolating confirmed blockers from review items.
- **Deterministic Reporting**: Byte-for-byte reproducible JSON and human-readable console reports with semantic finding fingerprints.
- **Safe Automated Fixes**: Atomic writes, Git clean checks, in-memory patch trial, postcondition verification, and rescan before any disk modification.
- **Project Validation**: In-memory compilation and strict XML validation with isolated scratch directories and zero bytecode (`.pyc`) residue.
- **Baseline Management**: Wave findings with mandatory audit reasons and version-locked compatibility guarantees.

---

## Installation

Install the pre-built wheel using standard pip in an environment with Python 3.11+:

```bash
pip install odoo_migrator-0.1.0-py3-none-any.whl
```

Verify installation:
```bash
odoo-migrator --version
odoo-migrator doctor
```

---

## Configuration (`odoo-migrator.toml`)

Create an `odoo-migrator.toml` file in your project root:

```toml
[project]
addons_paths = ["./custom_addons"]

[migration]
from_version = 16
to_version = 19

[target]
community_path = "/path/to/odoo19/odoo"
enterprise_path = "/path/to/odoo19/enterprise"

[scan]
include_tests = true
include_demo = true
include_vendor = false
include_description_assets = false

[output]
json_report = ".odoo-migrator/report.json"
```

---

## Command Reference

`odoo-migrator` provides 8 core subcommands:

### 1. `doctor`
Verify environment, dependencies, configuration, and target index cache readiness.
```bash
odoo-migrator doctor [--config odoo-migrator.toml]
```

### 2. `index`
Build or update the local Odoo 19 target source index cache.
```bash
odoo-migrator index [--config odoo-migrator.toml] [--force]
```

### 3. `scan`
Scan custom addons for migration issues (read-only).
```bash
odoo-migrator scan [--config odoo-migrator.toml] [--format human|json] [--output report.json] [--fail-on confirmed|high|review] [--baseline baseline.json]
```

### 4. `fix`
Apply automated safe fixes directly to disk or generate proposal diffs.
```bash
# Preview proposed fixes without modifying files:
odoo-migrator fix --propose [--config odoo-migrator.toml]

# Apply safe allowlisted fixes to disk (requires clean Git working tree):
odoo-migrator fix --safe [--allow-dirty] [--config odoo-migrator.toml]
```

### 5. `validate`
Validate Python, XML, and manifest syntax, and verify fix idempotence.
```bash
# Syntax validation:
odoo-migrator validate [--config odoo-migrator.toml]

# Idempotence verification (fails if any safe fix remains applicable):
odoo-migrator validate --idempotence [--config odoo-migrator.toml]
```

### 6. `report`
Display or inspect a saved JSON finding report.
```bash
odoo-migrator report --input .odoo-migrator/report.json [--show-waived]
```

### 7. `explain`
Explain a migration rule, rationale, and recommended manual remediation.
```bash
odoo-migrator explain XML18-VIEW-TREE-LIST-001
```

### 8. `baseline`
Generate baseline waivers for legacy or deferred findings. Blocker and high-confidence findings require an explicit `--reason`.
```bash
odoo-migrator baseline create --output baseline.json --reason "Technical debt tracked in ticket #123"
```

---

## Exit Code Contract

| Code | Meaning | Triggers |
|------|---------|----------|
| `0`  | Success / Clean | No findings, findings below `--fail-on` threshold, or successful command execution. |
| `1`  | Review Warnings | Non-blocker findings meet or cross configured `--fail-on` threshold (`high` or `review`). |
| `2`  | Confirmed Blocker | At least one active confirmed blocker finding exists (strictly dominates thresholds). |
| `3`  | Fatal Config / Environment Error | Missing configuration, invalid paths, duplicate module names, or corrupted cache. |
| `4`  | Validation / Fix Failure | Syntax error detected, safe fix write failure, or idempotence check failed. |

---

## Safe Fix Guarantees

Automated fixing follows strict safety invariants:
1. **Allowlist Only**: Only promoted rules marked `SAFE_AUTO` with `MECHANICAL` risk (`XML18-VIEW-TREE-LIST-001`) are eligible.
2. **Git Working Tree Protection**: Refuses to modify files with uncommitted Git changes unless `--allow-dirty` is passed.
3. **Atomic Replacement**: Writes to directory-local temporary files followed by atomic filesystem replacement (`os.replace`).
4. **Pre-Write In-Memory Validation**: Parses transformed candidate content in-memory with strict XML parsers before touching disk.
5. **Rescan Verification**: Verifies that the proposed patch completely clears the original finding.

## Local web application

The optional web app provides a Chakra UI dashboard, saved projects, a resumable
guided workflow, searchable findings, colored unified/side-by-side diffs,
selective safe fixes, validation, baselines, immutable run history, and report
comparison. English UI, light/dark/system appearance, and responsive navigation
are included.

Install a wheel that contains the built frontend:

```bash
pip install 'odoo-migrator[web]'
odoo-migrator web
```

The server listens on **127.0.0.1:8765** and opens the browser. Use
`--no-open`, `--port 8766`, or `--data-dir /path/to/local-data` to override
startup behavior. Metadata and artifacts default to
`$XDG_DATA_HOME/odoo-migrator` (or `~/.local/share/odoo-migrator`).
Node is not required to run an installed wheel. The application makes no external
runtime calls and does not connect to an Odoo database.

### Build from this checkout

Python 3.11+ and Node 20.19+ are required to develop/build:

```bash
python -m pip install -e '.[web,dev,web-test]'
cd frontend
npm ci
npm run build
cd ..
odoo-migrator web --no-open
```

The frontend build writes bundled assets into `src/odoo_migrator/web/static`;
these files are included in the Python wheel. Rebuild before packaging:

```bash
python -m pip wheel . --no-deps --no-build-isolation -w dist
```

For frontend development, `npm run dev` in `frontend` proxies API requests to the
Python server on port 8765. Run both processes locally.

### First project

1. Add a project by its absolute folder path and existing or new TOML config.
2. Open **Project Settings**, check addons/source paths, and explicitly save.
3. Start **Guided Workflow**, or use the sidebar pages independently.
4. Run Doctor, build the target index, then scan.
5. Generate a fix preview. Select file paths/rule IDs and generate a new preview
   after changing that selection. Apply only after reviewing the displayed diff.
6. Validate and scan again. Compare reports with matching configuration,
   versions, rule set and target-index fingerprints.

The workflow pauses at each step. A missing initial index is reported by Doctor,
but does not prevent advancing to the index-building step. Updating configuration
invalidates workflow progress while preserving prior run artifacts.

### CLI parity and selective fixes

Every web operation displays its equivalent CLI command and working directory.
All core operations use the same structured Python services. CLI runs are not
automatically added to the web history; import their JSON reports in **Reports**.

```bash
odoo-migrator fix --propose --config odoo-migrator.toml \
  --file custom_addons/sale_custom/views/order.xml \
  --rule XML18-VIEW-TREE-LIST-001

odoo-migrator fix --safe --config odoo-migrator.toml \
  --file custom_addons/sale_custom/views/order.xml \
  --rule XML18-VIEW-TREE-LIST-001
```

Both `--file` and `--rule` are repeatable: OR within each list and AND between
lists. Omit a list to include all eligible matches in that dimension. Python
field `states=` stays **manual-only**. The web app refuses stale previews and
rechecks Git before writing. Optional backups have distinct names per source.
Writes are atomic per file, not a transaction across the entire project; partial
failures remain visible.

One subprocess operation runs at a time. Refreshing/closing the browser does not
stop it. Queued work can be cancelled; active work cannot be cancelled in v1.
After an unexpected server exit, unfinished operations are marked interrupted
and are never automatically replayed. Graceful server shutdown waits for the
current operation to finish.

The API uses a local same-site session, CSRF checks and Host/Origin checks.
Filesystem browsing is limited to the project, home, application-data and
configured source/addons roots; protected Odoo reference trees cannot be write
targets. Removing a project unregisters it without deleting its code.

### Tests

```bash
python -m pytest
python -m pytest tests/web_api
cd frontend
npm test
npx playwright install chromium
npm run test:e2e
```

The browser test starts a dedicated localhost server and creates disposable
fixtures under the OS temporary directory. An existing Chromium binary can be
selected with `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`.
