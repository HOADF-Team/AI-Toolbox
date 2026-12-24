# ISSUE-021 — Integrity bundle version is not validated

**Status:** FIXED (PR #552 validation pending)  
**Component:** `scripts/artifact_integrity.py::verify_integrity_bundle`  
**Baseline main SHA:** `b55fec420feab559b6d8e942180f2aa20fa42a7c`

## Finding

The public verifier checked the signed statement version, signature algorithm, key ID, envelope and evidence, but did not inspect the outer `bundle_version` field. Consequently a bundle with a missing, malformed, or unsupported outer format version could still be accepted as `verified` if its signed statement and signature were otherwise valid.

This is a format-contract validation defect, not evidence that Ed25519 verification can be bypassed. The creator and integration example emit version `1.0`; the verifier should fail closed for any other or absent value rather than silently interpreting it as version 1.0.

## Change

- Require `bundle_version == "1.0"` before processing the rest of the bundle.
- Add regression coverage for absent, empty, unsupported, list, and object values.
- Preserve the existing signature and statement verification flow.

## Pull request

- [PR #552](https://github.com/HOADF-Team/AI-Toolbox/pull/552), head SHA: `9cddf44ffe217bbe90f80c6ca70ccad6364edeb9`.

## Validation

- Focused test: pending.
- Full Python quality / required PR checks: pending.
- Post-merge CI: pending.

## Scope

This finding concerns the outer integrity-bundle format version only. It does not assert a signature-forgery vulnerability or validate all artifact provenance semantics.
