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
