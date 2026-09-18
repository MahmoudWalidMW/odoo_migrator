# Known Limitations

This document tracks known architectural and functional limitations in `odoo-migrator`.

## Phase 1 Limitations
- **No Migration Rules Yet**: Phase 1 establishes the domain model, configuration, discovery, file classification, and reporting foundation. Rule evaluation and target-source indexing begin in subsequent phases.
- **No Source Rewriting / Fix Application**: Fix application and validation engines are scheduled for Phase 5.
- **Offline Only**: Runtime does not fetch external resources or remote registries.
