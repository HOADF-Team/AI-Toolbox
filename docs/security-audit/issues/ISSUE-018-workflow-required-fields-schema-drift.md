# ISSUE-018 — Workflow required fields can drift from payload schemas

**Type:** confirmed validation-contract consistency defect  
**Status:** PASSED  
**Component:** `scripts/handoff_payload_schemas.py`, `validate_stage_payloads()`, `CATALOG/workflows/workflows.json`, `CATALOG/handoff-payload-schemas.json`

## Finding

Workflow stages declare `required_fields`, but the field-level payload validator previously ignored that declaration and relied only on the separate payload-schema registry. If a workflow author added a required field without adding a corresponding required schema field, the validator could still return `passed`. The current reviewed fixture happens to keep the two lists aligned; the defect is that future drift was not detected.

## Fix

- Validate that each stage's `required_fields` is an array of unique, non-empty strings.
- Require an exact match between the workflow's required field names and the required fields in the schemas for that stage's declared output artifact types.
- Keep existing schema validation responsible for checking that each required field is present and has the declared type.
- Add regressions for a field added only to the workflow, a field removed only from the workflow, and malformed required-field entries.

## Evidence and validation

- Baseline main: `b7c079d97236276628e509b490b86c132ca0b733`.
- Fix PR [#547](https://github.com/HOADF-Team/AI-Toolbox/pull/547) squash-merged.
- Verified merge/main SHA: `ecfbf611f194cd24ba27815db68da63db041dc1d`.
- Regression tests cover required fields added/removed only in workflow and malformed required-field entries.
- All 5 required PR checks passed; post-merge CI on exact main SHA: 5/5 success.

## Scope

This is a validator contract-drift finding in the synthetic handoff payload workflow. It does not establish a remote execution path, permission bypass, or runtime Skill execution.
