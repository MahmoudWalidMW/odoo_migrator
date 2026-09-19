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
