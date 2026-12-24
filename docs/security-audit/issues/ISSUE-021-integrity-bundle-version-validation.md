# ISSUE-021 — Integrity bundle version is not validated

**Status:** PASSED  
**Component:** `scripts/artifact_integrity.py::verify_integrity_bundle`  
**Baseline main SHA:** `b55fec420feab559b6d8e942180f2aa20fa42a7c`

## Finding

The public verifier checked the signed statement version, signature algorithm, key ID, envelope and evidence, but did not inspect the outer `bundle_version` field. Consequently a bundle with a missing, malformed, or unsupported outer format version could still be accepted as `verified` if its signed statement and signature were otherwise valid.

This was a format-contract validation defect, not evidence that Ed25519 verification could be bypassed. The creator and integration example emit version `1.0`; the verifier must fail closed for any other or absent value rather than silently interpreting it as version 1.0.

## Change

- Require `bundle_version == "1.0"` before processing the rest of the bundle.
- Add regression coverage for unsupported, empty, list, object, and missing values.
- Preserve the existing signature and statement verification flow.

## Pull request and merge

- [PR #552](https://github.com/HOADF-Team/AI-Toolbox/pull/552), branch `fix/artifact-integrity-bundle-version-validation`.
- Final PR head SHA: `6fbcb81a007c87474a5d2e29c88ee612d90b59c1`.
- PR #552 was squash-merged.
- Confirmed merge / main SHA: `71195ba3b13afbfb1aa4376e9aa1b88a719140a5`.

## Validation evidence

- Regression test in `TESTS/test_artifact_integrity.py` covers unsupported and malformed outer versions, including an absent `bundle_version`.
- All required PR checks completed successfully, including Python quality (Ruff, mypy and unit tests); signed publication was skipped as expected for a pull request.
- Post-merge checks on the exact main SHA `71195ba3b13afbfb1aa4376e9aa1b88a719140a5`: **8 successful, 1 skipped as expected, 0 failures, 0 pending**.
- Ruff and mypy, Windows bounded-process runtime, Hummingbot Kraken paper smoke, Freqtrade backtest, security tools, external Skills mapping, catalog validation, and signed source SBOM publication completed successfully.
- The separate source SBOM generation check was skipped on this push path; the SBOM/provenance workflow and signed publication completed successfully.

## Scope

This finding concerns validation of the outer integrity-bundle format version only. It does not assert a signature-forgery vulnerability or establish that all artifact provenance semantics have been audited.
