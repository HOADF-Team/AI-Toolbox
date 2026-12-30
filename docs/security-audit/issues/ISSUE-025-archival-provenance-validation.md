# ISSUE-025 — Archival verifier accepted structurally invalid provenance envelopes

**Status:** PASSED  
**Baseline main SHA:** `472740b42b6b010f8c20f8a57a691f18d5489c78`  
**Branch:** `security/issue-025-archival-provenance-schema-2026-12-30`  
**Components:** `scripts/archival_verification.py`, `scripts/artifact_provenance.py`, `TESTS/test_archival_verification.py`

## Finding

`verify_archived_bundle()` accepted any dictionary as an envelope, then used only `producer.id`, `artifact_type`, and a signed timestamp to resolve historical trust. It verified the signature and evidence manifest but did not call `validate_provenance_envelope()`.

A caller could therefore sign a dictionary containing only those fields and evidence references. The signature could be valid and the evidence hashes correct, while required provenance fields such as `envelope_version`, `artifact_id`, `source`, `inputs`, `payload`, and `verification` were absent. The standalone archival helper could still return `archived_verified`. This is a confirmed validation-contract gap; it does not demonstrate key compromise, signature forgery, or remote code execution.

The higher-level runtime archive verifier already validates provenance before invoking this helper. The gap was in direct use of the public standalone archival verifier.

## Remediation

- Call `validate_provenance_envelope(envelope)` at the start of `verify_archived_bundle()`.
- Reject every non-passing structural report with `IntegrityVerificationError("archived_provenance_envelope_invalid")`.
- Add a regression test that signs a deliberately incomplete envelope and confirms archival verification fails closed.
- Preserve the existing valid v1/v2 envelope behavior.

## Validation

- Initial code-path review: confirmed on baseline `472740b42b6b010f8c20f8a57a691f18d5489c78`.
- Regression test added: `ArchivalVerificationTests.test_invalid_provenance_envelope_is_not_archived_verified`.
- PR #577 merged; implementation commit `4497c78ef9cf0f2a6fb067c8b87d83f1d909a2ef` is current `main`.
- Post-merge CI on that exact SHA: 6/6 workflows completed successfully (Python quality, Security tools, SBOM/provenance, Personal-AI-Library compatibility, Trading engines, Validate catalog). SBOM publication was conditionally skipped; SBOM generation/verification succeeded.

## Scope and limitations

This finding concerns structural provenance validation in the standalone archival verifier. It does not claim that a valid signature proves producer identity, evidence truthfulness, real runtime execution, or host trust-root provisioning. Existing protections for signature verification, evidence hashes, key lifecycle, timestamps, and history anchors remain separate controls.

## Next step

No further action is required unless the provenance schema or archival verifier changes.
