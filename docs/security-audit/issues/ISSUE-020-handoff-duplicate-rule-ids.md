# ISSUE-020 — Duplicate handoff rule identifiers make validation reports ambiguous

**Type:** confirmed validation/report-integrity defect  
**Status:** FIXED (PR validation pending)  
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
- Changed files: `scripts/handoff_contract.py`, `TESTS/test_handoff_contract.py`, this issue card.
- Focused and CI results: pending PR validation. The PR was extended to cover cross-namespace collisions; wait for the refreshed required checks. Do not mark PASSED before successful required checks and post-merge CI.

## Scope

This finding concerns uniqueness of declarative rule IDs and their report entries. Stage IDs and artifact references have separate existing uniqueness checks.
