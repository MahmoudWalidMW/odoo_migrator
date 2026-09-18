# Odoo Migrator v2

Deterministic offline migration assistant for Odoo custom addons.
Targeting Odoo 16 -> 19.

## Supported Versions
- Source: Odoo 16
- Target: Odoo 19

## Design Philosophy
- Pure offline operation at runtime.
- Deterministic output.
- Target source inspection as ground truth.
- High signal-to-noise ratio: separates confirmed blockers from heuristics.
