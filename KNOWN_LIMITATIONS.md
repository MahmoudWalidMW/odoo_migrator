# Known Limitations

This document tracks known architectural and functional limitations in `odoo-migrator`.

## Phase 1 Limitations
- **No Migration Rules Yet**: Phase 1 establishes the domain model, configuration, discovery, file classification, and reporting foundation. Rule evaluation begins in Phase 4.
- **No Source Rewriting / Fix Application**: Fix application and validation engines are scheduled for Phase 5.
- **Offline Only**: Runtime does not fetch external resources or remote registries.

## Phase 2 Target Source Index Limitations
- **Static Source Indexing Only**: The target index uses static Python AST and strict XML parsing. It does not emulate the full Odoo ORM registry, dynamic metaclasses, runtime view composition, or runtime monkeypatching.
- **Direct View Lookup vs. Runtime-Composed Views**: Views are indexed with their direct `inherit_id` and raw architecture. Full multi-tier XPath composition across arbitrarily deep inheritance graphs is not evaluated at index time.
- **Incomplete Inheritance Safety**: If an ancestor model or delegation target cannot be statically resolved, field and method absence queries return `InheritanceCertainty.UNKNOWN` rather than falsely asserting absence.
## Phase 3 Scanner Limitations
- **Static observations only**: Dynamic Python values, runtime registry behavior, composed inherited views, and JavaScript grammar beyond the conservative syntax patterns remain unresolved rather than guessed.
