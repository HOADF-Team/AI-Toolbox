# ISSUE-026 — Temporary private-key cleanup regression coverage

**Status:** FIXED (validation pending)  
**Baseline main SHA:** `4497c78ef9cf0f2a6fb067c8b87d83f1d909a2ef`  
**Branch:** `test/artifact-signing-temp-key-cleanup-2026-12-30`  
**Components:** `scripts/artifact_signing.py`, `TESTS/test_artifact_signing.py`

## Finding

The signing helper creates a private-key snapshot under a `tempfile.TemporaryDirectory` context manager. The directory is configured to be removed when the context exits, including normal Python exception unwinding and `KeyboardInterrupt`. OpenSSL is invoked through `run_bounded_process`, which bounds execution time and terminates the child process tree on timeout on supported platforms.

The existing signing tests covered private-key permissions, key mismatch, path/symlink safety and signature correctness, but did not directly assert that the temporary key directory disappears after:
- failure during OpenSSL private-key validation;
- failure during OpenSSL signing;
- interruption of the Python operation with `KeyboardInterrupt`.

Static review did not establish a cleanup defect. This is a regression-coverage gap, not a confirmed key leak or exploitable vulnerability.

## Remediation

- Add tests that capture the actual temporary directory created by `create_integrity_bundle()`.
- Assert that the directory no longer exists after OpenSSL validation failure.
- Assert that the directory no longer exists after OpenSSL signing failure.
- Assert that the directory no longer exists when `KeyboardInterrupt` unwinds the context manager.
- Do not claim secure physical erasure: `TemporaryDirectory` removes filesystem entries but cannot guarantee forensic sanitization of SSD blocks, filesystem journals, snapshots or backups.

## Validation

- Static source review on baseline `4497c78ef9cf0f2a6fb067c8b87d83f1d909a2ef`.
- Regression tests added; targeted execution and required CI pending.
- Status remains FIXED until the targeted tests and required PR checks pass.

## Scope and limitations

This work validates process-level temporary-directory cleanup under ordinary Python exception unwinding and OpenSSL failures. It does not guarantee cleanup after uncatchable termination such as `SIGKILL`, abrupt power loss, kernel crash, or storage-layer retention. It also does not zeroize immutable Python `bytes` copies from process memory.

## Next step

Run the three focused cleanup regressions, then the required PR CI and exact-SHA post-merge CI.