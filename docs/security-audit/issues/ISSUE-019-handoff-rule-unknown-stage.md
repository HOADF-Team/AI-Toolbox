# ISSUE-019 — Handoff rules can pass against unknown workflow stages

**Type:** confirmed validation false-positive  
**Status:** FIXED (PR validation pending)  
**Component:** `scripts/handoff_contract.py`, `validate_handoff_chain()`

## Finding

A rule with a `stage` value that does not exist in the workflow was resolved through `indexed.get(stage_id, {})`. For rule types such as `is_empty`, a missing path in that fallback object evaluates as empty and can satisfy the rule. An explicitly empty stage string was also treated as a workflow-wide rule rather than rejected.

## Fix

- When a rule explicitly declares `stage`, require a non-empty string.
- Require the referenced stage to exist in the validated workflow stage index.
- Preserve workflow-wide rules only when the `stage` property is omitted.
- Add regression tests for unknown and empty stage references.

## Evidence and validation

- Baseline main: `ecfbf611f194cd24ba27815db68da63db041dc1d`.
- Reproduction: append an `is_empty` rule targeting an unknown stage; previous code resolves an empty object and accepts the missing value.
- Branch: `fix/handoff-contract-reject-unknown-rule-stages`.
- Changed files: `scripts/handoff_contract.py`, `TESTS/test_handoff_contract.py`, this issue card.
- Focused and CI results: pending PR validation. Do not mark PASSED before successful required checks and post-merge CI.

## Scope

This is a false-positive in declarative handoff contract validation. The validator remains local and does not execute Skills, LLMs, or remote actions.
