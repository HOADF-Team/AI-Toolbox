# ISSUE-016 — Malformed handoff contracts can crash the validator

**Type:** confirmed input-validation / fail-closed robustness defect  
**Status:** FIXED (PR validation pending)  
**Component:** `scripts/handoff_contract.py::validate_handoff_chain`, `scripts/validate_handoff_chain.py::main`

## Root cause

The generic handoff validator assumed that `contract.stages`, each stage, each artifact, and each rule already had the expected object/array shape. The CLI also indexed `stage["id"]` and constructed artifact paths before validating stage records. A malformed but valid JSON contract (for example, `{"stages":[null]}`) therefore raised an uncaught `TypeError` instead of producing a controlled validation failure. Malformed direct API inputs could similarly raise `AttributeError`. In addition, an empty contract with no stages and no artifacts could receive `status=passed`, even though no handoff was validated.

This is a robustness and input-validation defect in a local file-based validator. It is not evidence of remote code execution or an authorization bypass.

## Fix

- Validate top-level contract/artifact shapes and stage/rule record types before dereferencing them.
- Return a failed validation report for malformed structures instead of leaking exceptions.
- Reject empty workflow contracts so a zero-stage, zero-artifact chain cannot be reported as passed.
- Validate CLI stage objects and bounded path-safe stage IDs before reading any stage artifact file.
- Add regression tests for non-array stages, non-object stage/artifact/rule entries, and CLI rejection before artifact path access.

## Evidence and validation

- Baseline main: `a95696e792b9d19c96db834143d2cd471e81b278`.
- Branch: `fix/handoff-contract-malformed-inputs`.
- Changed files: `scripts/handoff_contract.py`, `scripts/validate_handoff_chain.py`, `TESTS/test_handoff_contract.py`.
- Focused and full test results: pending PR CI, including an explicit regression that empty workflows cannot pass.
- Status remains FIXED until the tests and required checks pass and post-merge CI is confirmed.

## Scope

This finding concerns malformed input handling in the generic handoff contract validator and its CLI. It does not claim that every handoff API or external host integration has been fully audited.
