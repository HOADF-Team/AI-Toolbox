# ISSUE-020 — Duplicate handoff rule identifiers make validation reports ambiguous

**Type:** confirmed validation/report-integrity defect  
**Status:** FIXED (PR validation pending)  
**Component:** `scripts/handoff_contract.py`

## Finding

The generic handoff validator accepted multiple rules with the same non-empty `id`. Each rule emitted a report check using that same identifier. A report could therefore contain indistinguishable check entries, and a failure could not be reliably attributed to one rule by its ID.

## Fix

- Count valid rule identifiers before evaluating rules.
- Reject every occurrence of a duplicated identifier with an index-qualified check ID.
- Skip evaluation of duplicate-ID rules so the report cannot present either as an unambiguous successful rule.
- Add a regression test that confirms duplicate identifiers fail and emitted check identifiers remain unique for this case.

## Evidence and validation

- Baseline main: `64b422425c69405d19b718c0b8e66b139b0370c5`.
- Reproduction: append a second rule using the first rule's ID; prior validator emitted two checks with the same ID and did not reject the contract for identifier duplication.
- Branch: `fix/handoff-contract-unique-rule-ids`.
- Changed files: `scripts/handoff_contract.py`, `TESTS/test_handoff_contract.py`, this issue card.
- Focused and CI results: pending PR validation. Do not mark PASSED before successful required checks and post-merge CI.

## Scope

This finding concerns uniqueness of declarative rule IDs and their report entries. Stage IDs and artifact references have separate existing uniqueness checks.
