# ISSUE-026 — Private-key temporary-file and in-process buffer lifecycle

**Status:** FIXED (targeted tests and required CI pending)  
**Baseline main SHA:** `4497c78ef9cf0f2a6fb067c8b87d83f1d909a2ef`  
**Branch:** `test/artifact-signing-temp-key-cleanup-2026-12-30`  
**PR:** #578  
**Components:** `scripts/artifact_signing.py`, `TESTS/test_artifact_signing.py`

## Finding

Static review found no confirmed failure to remove the temporary private-key directory: it is scoped by `tempfile.TemporaryDirectory`. The previous implementation did, however, read the private key into an immutable `bytes` object before validating evidence files and retained that reference throughout signing. Python cannot reliably overwrite immutable bytes.

This was a key-lifetime hardening gap, not evidence of remote exploitation, key disclosure, or a confirmed vulnerability.

## Remediation

- Move private-key reading until after envelope, evidence and execution-context validation.
- Convert the returned key material into a mutable `bytearray` working buffer.
- Write the protected `0600` temporary snapshot, then overwrite the mutable buffer before launching OpenSSL.
- Overwrite the buffer again in `finally`, covering snapshot-write errors, OpenSSL failures and Python interruption.
- Add regression tests proving the key is not read before evidence validation and that the mutable buffer contains only zero bytes after success and interruption.
- Retain the existing temporary-directory cleanup regressions for OpenSSL validation failure, signing failure and `KeyboardInterrupt`.

## Validation

- Baseline static review: `4497c78ef9cf0f2a6fb067c8b87d83f1d909a2ef`.
- Implementation and regression tests committed to the PR branch.
- Targeted test execution and required PR CI are pending; do not mark PASSED until successful evidence is available.

## Scope and limitations

The change shortens the lifetime of the Python-owned mutable working buffer and explicitly overwrites that buffer. It does **not** prove complete zeroization of all process memory: `read_regular_file()` returns immutable bytes before conversion, Python allocators/interpreters may retain copies, and OpenSSL maintains its own key material. Nor does it protect against process-memory dumps, swap, debugger access, full process compromise, `SIGKILL`, power loss, filesystem snapshots/journals or forensic recovery of storage blocks.

For stronger custody guarantees, a future host integration may use an HSM or operating-system key provider so raw private-key bytes are not exported into this Python process.

## Next step

Run the focused signing tests, then all required PR checks. After merge, verify all workflows on the exact new `main` SHA and synchronize the register.
