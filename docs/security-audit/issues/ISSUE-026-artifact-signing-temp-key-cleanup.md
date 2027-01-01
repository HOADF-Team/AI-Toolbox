# ISSUE-026 — Private-key temporary-file and in-process buffer lifecycle

**Status:** PASSED  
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
- PR #578 was squash-merged at `07d91db6ca3044bdffed0d41cd2c0410e4a8a621`.
- PR-head CI completed 6/6 workflows successfully.
- The Security tools workflow on the merge commit reported the then-unfixed Mockoon `minimatch` CVE-2026-162207, which is tracked separately as ISSUE-027. This was not a failure of the key-lifecycle tests.
- After ISSUE-027 remediation in PRs #579 and #580, post-merge CI on current `main` SHA `b5d928c0944244bdffed0d41cd2c0410e4a8a621` completed 5/5 workflows successfully; Security tools, Python quality, Windows bounded-process, Skills compatibility, SBOM/provenance and Trading engines checks are successful. SBOM generation was conditionally skipped while signed SBOM publication succeeded.

## Scope and limitations

The change shortens the lifetime of the Python-owned mutable working buffer and explicitly overwrites that buffer. It does **not** prove complete zeroization of all process memory: `read_regular_file()` returns immutable bytes before conversion, Python allocators/interpreters may retain copies, and OpenSSL maintains its own key material. Nor does it protect against process-memory dumps, swap, debugger access, full process compromise, `SIGKILL`, power loss, filesystem snapshots/journals or forensic recovery of storage blocks.

For stronger custody guarantees, a future host integration may use an HSM or operating-system key provider so raw private-key bytes are not exported into this Python process.

## Final status

PASSED for the stated key-lifecycle hardening scope. This does not establish complete process-memory zeroization or eliminate the documented host/process/storage limitations.
