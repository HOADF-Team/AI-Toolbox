# ISSUE-017 — Handoff payload validator can accept empty workflows

**Type:** confirmed validation false-positive and malformed-input robustness defect  
**Status:** PASSED  
**Component:** `scripts/handoff_payload_schemas.py`, `validate_payload_schemas()`, `validate_stage_payloads()`

## Root cause

`validate_stage_payloads()` iterated over `workflow.stages` without requiring a non-empty stage list. With a valid schema catalog and interface catalog, an empty workflow and empty artifact list produced no errors and returned `status=passed`. The CLI accepts a workflow selected from its input catalog and could therefore report a successful validation despite validating no handoff stages.

The schema-definition validator also performed set membership on the untrusted `type` value without first checking that it was a string. A valid JSON schema document with an array/object in that field could raise an uncaught `TypeError` rather than return a failed report. Stage/interface/artifact collections also lacked consistent structural checks and exact one-artifact-per-stage accounting.

## Fix

- Require a non-empty workflow stage list.
- Validate workflow, interface catalog, interface records, artifact collection, stage IDs, declared outputs and interface output declarations before using them as mapping/set keys.
- Require exactly one stage artifact for each workflow stage and reject unexpected/duplicate artifacts.
- Validate the schema catalog before consuming its field definitions.
- Reject non-string schema type values and malformed nested schema structures without uncaught exceptions.
- Add direct API and CLI regression tests for empty workflows, malformed schema types, malformed interface/artifact records, and missing/unexpected stage artifacts.

## Evidence and validation

- Baseline main: `635ae13e0fd93613f9b6bd3bb8140b3187a70a52`.
- Fix PR [#546](https://github.com/HOADF-Team/AI-Toolbox/pull/546) squash-merged.
- Verified merge/main SHA: `b7c079d97236276628e509b490b86c132ca0b733`.
- Regression tests cover empty workflow direct API/CLI, malformed schema types and records, and missing/duplicate/unexpected stage artifacts.
- All 5 required PR checks passed; post-merge CI on exact main SHA: 5/5 success.

## Scope

This finding concerns the local field-level handoff payload validator and its CLI. It does not establish a remote execution path or a permission bypass, and it does not claim full JSON Schema compatibility.
