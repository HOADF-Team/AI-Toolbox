# ISSUE-019 — Handoff rules can pass against unknown workflow stages

**Type:** confirmed validation false-positive  
**Status:** PASSED  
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
- Fix PR [#548](https://github.com/HOADF-Team/AI-Toolbox/pull/548) squash-merged.
- Verified merge/main SHA: `64b422425c69405d19b718c0b8e66b139b0370c5`.
- Regression tests cover unknown and explicitly empty rule stage references.
- All 5 required PR checks passed; post-merge CI on exact main SHA: 5/5 success.

## Scope

This is a false-positive in declarative handoff contract validation. The validator remains local and does not execute Skills, LLMs, or remote actions.
