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
