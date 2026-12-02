# Odoo Migrator

Offline migration assistant for Odoo custom addons.
Supports upgrading from **Odoo 14, 15, 16, 17, 18** to **Odoo 17, 18, 19**.

---

## Overview

Odoo Migrator scans your custom Odoo modules offline (Python, XML, JS/OWL, SCSS, and `__manifest__.py`) without needing a running Odoo server. It automatically fixes safe syntax and API changes, and lists complex or business-logic issues for manual review.

### Key Features

- **Version Support (`14..18 -> 17..19`)**: Built-in rules and schemas for Odoo 17, 18, and 19.
- **3-Step Web UI**:
  - **1. Scan**: Finds issues and separates auto-fixable from manual items.
  - **2. Preview & Fix**: Shows diffs, validates changes, and supports one-click rollback.
  - **3. Reports & Ignored**: Exports reports (HTML, PDF, Markdown, CSV, JSON) and manages ignored issues.
- **Custom Source Indexing**: Point to your local Odoo Community and Enterprise source paths in Settings for accurate schema checks.
- **Safe by Default**: Auto-fixes only safe syntax/API changes; raw SQL and logic changes stay manual.

---

## Requirements

- **Python 3.11+**

---

## Installation

Using [`pipx`](https://pipx.pypa.io/) (recommended — installs in an isolated environment and works globally):

```bash
pipx install git+https://github.com/MahmoudWalidMW/odoo_migrator.git
```

Or using `pip` inside a virtual environment:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install git+https://github.com/MahmoudWalidMW/odoo_migrator.git
```

> **For contributors (editable install):**
> ```bash
> git clone https://github.com/MahmoudWalidMW/odoo_migrator.git && cd odoo_migrator
> pip install -e ".[dev]"
> # Rebuild frontend assets if modified: cd frontend && npm ci && npm run build
> ```

---

## Usage

```bash
odoo-migrator
```

Or run as a Python module:

```bash
python -m odoo_migrator
```

Opens automatically at `http://127.0.0.1:8765`.

### Options

| Flag | Description | Default |
| --- | --- | --- |
| `--port <PORT>` | Server port (or set `ODOO_MIGRATOR_PORT`) | `8765` |
| `--no-open` | Do not open the browser automatically | `False` |
| `--data-dir <PATH>` | Custom directory for workspace data | App data dir |
| `--version` | Show version and exit | - |

---

## License

Developed by **Mahmoud Walid** | Licensed under **GNU GPLv3** ([LICENSE](LICENSE)).
