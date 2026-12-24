# ISSUE-020 — Duplicate handoff rule identifiers make validation reports ambiguous

**Type:** confirmed validation/report-integrity defect  
**Status:** PASSED  
**Component:** `scripts/handoff_contract.py`

## Finding

The generic handoff validator accepted multiple rules with the same non-empty `id`. Each rule emitted a report check using that same identifier. In addition, a rule ID could collide with a generated stage-check ID (for example, `crypto-security.input_ref`). A report could therefore contain indistinguishable check entries across rule and stage namespaces.

## Fix

- Count valid rule identifiers before evaluating rules.
- Reject every occurrence of a duplicated rule identifier with an index-qualified check ID.
- Enforce uniqueness centrally for every emitted report check, including stage checks and rule checks.
- When a generated check ID collides, fail that check and assign a collision-free diagnostic ID; reserve generated diagnostic IDs against caller-supplied IDs.
- Add regression tests for duplicate rule IDs, stage/rule namespace collisions, and collisions with generated diagnostic IDs.

## Evidence and validation

- Baseline main: `64b422425c69405d19b718c0b8e66b139b0370c5`.
- Reproduction: append a second rule using the first rule's ID; prior validator emitted two checks with the same ID and did not reject the contract for identifier duplication.
- Branch: `fix/handoff-contract-unique-rule-ids`.
- Fix PR: [#549](https://github.com/HOADF-Team/AI-Toolbox/pull/549), squash-merged.
- Fix merge / verified main SHA: `96b2e012696514c81a8eb06d8f58965e3d0ac59a`.
- Changed implementation and regression tests: `scripts/handoff_contract.py`, `TESTS/test_handoff_contract.py`.
- Regression coverage: duplicate rule IDs, collision with generated stage-check IDs, and collision with a caller-supplied diagnostic ID.
- PR validation on final head `28fbc0b75e4225e31fdab8c371c8ada0ceadaacd`: all 5 required workflows completed successfully; signed publication job was skipped as expected for a pull request.
- Post-merge CI on exact main SHA `96b2e012696514c81a8eb06d8f58965e3d0ac59a`: all 5 workflows completed successfully — Python quality, security tools, catalog validation, Personal-AI-Library compatibility, and SBOM/build provenance.

## Scope

This finding concerns uniqueness of declarative rule IDs and their report entries. Stage IDs and artifact references have separate existing uniqueness checks. PASSED applies to this finding and its regression/CI evidence; it is not a statement that the entire handoff subsystem or repository is free of defects.
