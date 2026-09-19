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

## Phase 4 Rule Engine Limitations
- **Absence Certainty Asymmetry**: Target entity presence can be proven on partial indices whenever the target entity is discovered. In contrast, target entity absence requires proven completeness (`IndexCoverage.COMPLETE_FOR_QUERY`), which strictly requires both Community and Enterprise target roots and clean, error-free target indexing. Community-only roots cannot prove global model absence because models may exist in Enterprise modules.
- **Dynamic Class and Model Declarations**: Python classes whose `_name` or `_inherit` attributes cannot be statically resolved evaluate to `ResolutionCertainty.UNKNOWN`, producing `model_certainty: unknown`. Evidence resolvers will conservatively report `EvidenceState.UNKNOWN` rather than evaluating presence or absence.
- **Unqualified XMLID Absence**: Unqualified XML IDs (lacking an explicit `module.` prefix) cannot confirm absence across target trees because module ownership cannot be statically bounded without target runtime loading.

## Phase 5 Safe Fixer Limitations
- **Initial Allowlist Bounded**: Automatic fixes are strictly limited to `XML18-VIEW-TREE-LIST-001` (`<tree>` to `<list>` in view architectures). All other rules remain manual-only or forbidden.
- **Contextual Proposal Mode**: Structural changes such as inherited XPath selectors are proposal-only (`--propose`); automatic rewriting of complex queries is disallowed.
- **Git Safety Requirement**: Automatic fixes require a clean git tree unless `--allow-dirty` is explicitly passed. Modifying read-only reference trees is permanently rejected.

- **Conservative Baseline Matching**: Baselines enforce exact source/target version, config fingerprint, and rule set fingerprint compatibility. Cross-version baseline reuse is explicitly prohibited; version mismatches are non-bypassable fatal errors.
- **Zero-Write Compilation Sandbox**: Python syntax validation uses in-memory compilation and isolated temporary directories to guarantee zero bytecode (`.pyc`) emission in scanned addon directories.
- **Single-Assignment Report Partition**: Findings are strictly classified into exactly one of 9 canonical groups by deterministic precedence; multi-category aggregation is forbidden.

## Phase 7 Regression Corpus and Release Limitations
- **Incident Corpus Scope**: The regression corpus covers minimized historical incidents and synthetic edge cases for the starter rules. It is not an exhaustive test of all possible third-party Odoo community modules.
- **Packaging Boundaries**: The binary wheel is an offline pure-Python distribution. Runtime dependencies (`lxml`, `libcst`, `rich`) must be present in the target Python environment or installed alongside the package.
- **Static Mutation Boundaries**: Safe fix application does not resolve complex manual refactorings such as JavaScript OWL transitions or dynamic ORM query restructuring; these require human developer review.
