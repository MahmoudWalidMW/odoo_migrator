# Incident Regression Corpus Guide

Each directory under `tests/fixtures/incidents/` captures a minimal, generic regression case.

## Required Structure

- `metadata.toml`:
  - `id`: Unique incident ID (e.g. `inc_008_batch_create`).
  - `title`: Concise description of the pattern.
  - `source_version` / `target_version`: Supported version pair (e.g. `16` -> `19`).
  - `capability`: One of `CorpusCapability` (`production_rule_regression`, `structural_scanner_regression`, `target_index_regression`).
  - `expected_findings`: List of expected `rule_id` strings.
  - `expected_safe_fix`: `true` only if the rule is `SAFE_AUTO` + `MECHANICAL` + allowlisted; `false` for all manual/semantic rules.
- `before/`: Minimal addon reproducing the source pattern.
- `after/`: Expected migrated addon (must emit 0 findings for `expected_findings`).

## Review Checklist

1. Pattern is 100% generic (no project-specific names or business logic).
2. `expected_safe_fix = false` cases must never propose or apply automatic patches.
3. Add or update assertions in `tests/unit/test_regression_corpus.py`.
